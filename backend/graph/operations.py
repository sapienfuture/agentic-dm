"""Knowledge graph CRUD operations."""

import uuid
from datetime import datetime

from backend.campaign.model import CAMPAIGN_PLANE
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA, LAYER_MAP, EntityType, RelationshipType


def _relationship_tokens(names) -> list[str]:
    """Every name as a `RelationshipType` value, or raise.

    Raises `ValueError` on anything this graph does not write, which the route
    turns into a 400. It refuses the whole request rather than dropping the bad
    half: a filter that quietly ignored an unknown type would answer a question
    the caller did not ask.
    """
    tokens = [
        RelationshipType(
            n.value if isinstance(n, RelationshipType) else str(n).strip()
        ).value
        for n in names
        if str(n).strip()
    ]
    if not tokens:
        raise ValueError("no relationship types given")
    return tokens


def _hops(max_hops: int) -> int:
    """A bounded integer, since this reaches the query as text.

    Cypher cannot parameterise a variable-length bound. FastAPI already types
    this `int`, which is what stops an injection through it; the CAP is here
    because an unbounded traversal of a 13,000-node graph is its own outage.
    """
    hops = int(max_hops)
    if not 1 <= hops <= 5:
        raise ValueError(f"max_hops must be between 1 and 5, got {hops}")
    return hops


class CampaignGraphOps:
    """Operations for the campaign knowledge graph."""

    def __init__(self):
        """Initialize and ensure schema exists."""
        self._ensure_schema()

    def _ensure_schema(self):
        """Create constraints and indexes if they don't exist."""
        with neo4j_session() as session:
            for constraint in GRAPH_SCHEMA["constraints"]:
                try:
                    session.run(constraint)
                except Exception:
                    pass  # Constraint may already exist

            for index in GRAPH_SCHEMA["indexes"]:
                try:
                    session.run(index)
                except Exception:
                    pass  # Index may already exist

    def create_entity(
        self,
        name: str,
        entity_type: str | EntityType,
        description: str | None = None,
        properties: dict | None = None,
        entity_id: str | None = None,
    ) -> dict:
        """Create a new entity in the graph.

        Args:
            name: Entity name
            entity_type: Type of entity (PC, NPC, LOCATION, etc.)
            description: Optional description
            properties: Additional properties
            entity_id: Optional custom ID (auto-generated if not provided)

        Returns:
            Created entity as dict
        """
        if isinstance(entity_type, EntityType):
            entity_type = entity_type.value

        entity_id = entity_id or str(uuid.uuid4())
        # The resolver filters on `plane`; an unstamped node is invisible to it.
        # Default to campaign — canon is written by the seed loader, which passes
        # plane explicitly.
        # PINNED, NOT DEFAULTED. This was `setdefault`, so a caller sending
        # `{"plane": "canon"}` won -- and `routes/campaign.py` hands the
        # `properties` dict straight through from the request body. Any
        # token-holder could mint a node on the book's own plane, which
        # `lookup` then serves to the model and the reader as the book's. The
        # canon plane is written by the seed loader and by nothing else.
        props = {k: v for k, v in (properties or {}).items() if k != "plane"}
        props["plane"] = CAMPAIGN_PLANE
        now = datetime.utcnow().isoformat()

        query = """
        CREATE (e:Entity {
            id: $id,
            name: $name,
            display_name: $name,
            entity_type: $entity_type,
            description: $description,
            created_at: $created_at,
            updated_at: $updated_at
        })
        SET e += $properties
        RETURN e
        """

        with neo4j_session() as session:
            result = session.run(
                query,
                id=entity_id,
                name=name,
                entity_type=entity_type,
                description=description,
                created_at=now,
                updated_at=now,
                properties=props,
            )
            record = result.single()
            return dict(record["e"]) if record else None

    def get_entity(self, entity_id: str) -> dict | None:
        """Get an entity by ID.

        Args:
            entity_id: The entity's unique ID

        Returns:
            Entity as dict or None if not found
        """
        query = """
        MATCH (e:Entity {id: $id})
        RETURN e
        """

        with neo4j_session() as session:
            result = session.run(query, id=entity_id)
            record = result.single()
            return dict(record["e"]) if record else None

    def update_entity(
        self,
        entity_id: str,
        updates: dict,
    ) -> dict | None:
        """Update an entity's properties.

        Args:
            entity_id: The entity's unique ID
            updates: Properties to update

        Returns:
            Updated entity as dict or None if not found
        """
        updates["updated_at"] = datetime.utcnow().isoformat()

        query = """
        MATCH (e:Entity {id: $id})
        SET e += $updates
        RETURN e
        """

        with neo4j_session() as session:
            result = session.run(query, id=entity_id, updates=updates)
            record = result.single()
            return dict(record["e"]) if record else None

    def delete_entity(self, entity_id: str) -> bool:
        """Delete an entity and its relationships.

        Args:
            entity_id: The entity's unique ID

        Returns:
            True if deleted, False if not found
        """
        query = """
        MATCH (e:Entity {id: $id})
        DETACH DELETE e
        RETURN count(e) as deleted
        """

        with neo4j_session() as session:
            result = session.run(query, id=entity_id)
            record = result.single()
            return record["deleted"] > 0 if record else False

    # SRD entity types that are shared across campaigns
    SRD_TYPES = {"SPELL", "CLASS", "RACE", "RULE", "ITEM"}
    # Campaign-scoped entity types
    CAMPAIGN_SCOPED_TYPES = {
        "NPC", "LOCATION", "QUEST", "EVENT", "FACTION", "LORE", "SETTING", "SHOP", "PC",
        "SESSION", "PLAYER",
    }

    #: "This entity belongs to no campaign in particular, so every campaign sees
    #: it" -- rules, spells, the SRD, and the book's own canon.
    #:
    #: `e.entity_type IS NULL OR` is load-bearing and must not be tidied away.
    #: `NOT NULL IN [...]` evaluates to NULL rather than true, and Cypher DROPS a
    #: row whose WHERE is NULL, so without it every node lacking the property
    #: vanishes from these queries -- not filtered, not errored, absent. Canon
    #: nodes have carried their type as a LABEL and no `entity_type` property
    #: since entities became globally unique, which silently emptied the canon
    #: plane out of `list_entities`, `search` and `get_full_graph`.
    #:
    #: One string, interpolated in three places, so the three cannot drift.
    SHARED_ENTITY_PREDICATE = "(e.entity_type IS NULL OR NOT e.entity_type IN $scoped_types)"

    def list_entities(
        self,
        entity_type: str | None = None,
        limit: int = 50,
        campaign_id: str | None = None,
    ) -> list[dict]:
        """List entities, optionally filtered by type and campaign.

        Args:
            entity_type: Filter by entity type
            limit: Maximum number of results
            campaign_id: Optional campaign ID to scope results

        Returns:
            List of entities as dicts
        """
        if campaign_id:
            # Return campaign-scoped entities + shared SRD entities
            if entity_type:
                query = f"""
                MATCH (e:Entity {{entity_type: $entity_type}})
                WHERE (e)-[:BELONGS_TO]->(:Entity {{id: $campaign_id}})
                   OR {self.SHARED_ENTITY_PREDICATE}
                RETURN e
                ORDER BY e.name
                LIMIT $limit
                """
                params = {
                    "entity_type": entity_type,
                    "limit": limit,
                    "campaign_id": campaign_id,
                    "scoped_types": list(self.CAMPAIGN_SCOPED_TYPES),
                }
            else:
                query = f"""
                MATCH (e:Entity)
                WHERE (e)-[:BELONGS_TO]->(:Entity {{id: $campaign_id}})
                   OR {self.SHARED_ENTITY_PREDICATE}
                RETURN e
                ORDER BY e.name
                LIMIT $limit
                """
                params = {
                    "limit": limit,
                    "campaign_id": campaign_id,
                    "scoped_types": list(self.CAMPAIGN_SCOPED_TYPES),
                }
        elif entity_type:
            query = """
            MATCH (e:Entity {entity_type: $entity_type})
            RETURN e
            ORDER BY e.name
            LIMIT $limit
            """
            params = {"entity_type": entity_type, "limit": limit}
        else:
            query = """
            MATCH (e:Entity)
            RETURN e
            ORDER BY e.name
            LIMIT $limit
            """
            params = {"limit": limit}

        with neo4j_session() as session:
            result = session.run(query, params)
            return [dict(record["e"]) for record in result]

    def create_relationship(
        self,
        source_id: str,
        target_id: str,
        relationship_type: str | RelationshipType,
        properties: dict | None = None,
    ) -> dict | None:
        """Create a relationship between two entities.

        Args:
            source_id: Source entity ID
            target_id: Target entity ID
            relationship_type: Type of relationship
            properties: Additional relationship properties

        Returns:
            Relationship info as dict or None if entities not found
        """
        # Coerce through the enum before interpolating into Cypher. A relationship
        # type cannot be parameterized, so this is the only thing keeping an
        # arbitrary caller string out of the query text.
        rel = RelationshipType(
            relationship_type.value
            if isinstance(relationship_type, RelationshipType)
            else relationship_type
        )
        relationship_type = rel.value

        # THE SAME PIN, AND THE MORE IMPORTANT ONE. A forged NODE eventually
        # trips `UNSUPPORTED_ENTITIES`, which fails on a canon entity no
        # mention names. A forged EDGE trips nothing: `lookup.EDGES` filters on
        # `r.plane` and `status <> 'rejected'`, so an edge stamped
        # `{"plane": "canon", "status": "accepted"}` between two real book
        # entities is served to a DM as the book's own derived fact, and no
        # invariant in this repository looks for it.
        props = {
            k: v for k, v in (properties or {}).items()
            if k not in ("plane", "status")
        }
        props["plane"] = CAMPAIGN_PLANE
        props["created_at"] = datetime.utcnow().isoformat()
        layer = LAYER_MAP[rel]
        if layer is not None:
            props.setdefault("layer", layer.value)

        # Use APOC or dynamic relationship creation
        query = f"""
        MATCH (source:Entity {{id: $source_id}})
        MATCH (target:Entity {{id: $target_id}})
        MERGE (source)-[r:{relationship_type}]->(target)
        SET r += $properties
        RETURN source.id as source, target.id as target, type(r) as type
        """

        with neo4j_session() as session:
            result = session.run(
                query,
                source_id=source_id,
                target_id=target_id,
                properties=props,
            )
            record = result.single()
            if record:
                return {
                    "source_id": record["source"],
                    "target_id": record["target"],
                    "relationship_type": record["type"],
                }
            return None

    def get_neighbors(
        self,
        entity_id: str,
        max_hops: int = 1,
        relationship_types: list[str] | None = None,
    ) -> list[dict]:
        """Get neighboring entities within N hops.

        Args:
            entity_id: Starting entity ID
            max_hops: Maximum relationship hops
            relationship_types: Filter by relationship types

        Returns:
            List of neighbor entities with relationship info
        """
        hops = _hops(max_hops)
        if relationship_types:
            # COERCED THROUGH THE ENUM, for the reason `create_relationship`
            # gives twenty lines up and this path did not follow: a relationship
            # type cannot be parameterised, so the enum is the only thing
            # keeping an arbitrary caller string out of the query text.
            # `relationship_types` arrives from a comma-split query parameter in
            # `routes/campaign.py`, and every method here runs on the FULL-WRITE
            # session -- so an uncoerced value closed the pattern and ran
            # whatever the caller put after it.
            rel_filter = "|".join(_relationship_tokens(relationship_types))
            query = f"""
            MATCH (start:Entity {{id: $id}})
            MATCH path = (start)-[r:{rel_filter}*1..{hops}]-(neighbor:Entity)
            RETURN DISTINCT neighbor,
                   [rel in relationships(path) | type(rel)] as relationship_types,
                   length(path) as distance
            ORDER BY distance
            """
        else:
            query = f"""
            MATCH (start:Entity {{id: $id}})
            MATCH path = (start)-[*1..{hops}]-(neighbor:Entity)
            RETURN DISTINCT neighbor,
                   [rel in relationships(path) | type(rel)] as relationship_types,
                   length(path) as distance
            ORDER BY distance
            """

        with neo4j_session() as session:
            result = session.run(query, id=entity_id)
            return [
                {
                    **dict(record["neighbor"]),
                    "relationship_types": record["relationship_types"],
                    "distance": record["distance"],
                }
                for record in result
            ]

    def search(
        self,
        query: str,
        entity_types: list[str] | None = None,
        limit: int = 10,
        campaign_id: str | None = None,
    ) -> list[dict]:
        """Search entities by name or description.

        Args:
            query: Search query
            entity_types: Filter by entity types
            limit: Maximum results
            campaign_id: Optional campaign ID to scope results

        Returns:
            Matching entities
        """
        # Build campaign scope filter
        campaign_filter = ""
        params: dict = {"query": query, "limit": limit}
        if campaign_id:
            campaign_filter = (
                "AND ((e)-[:BELONGS_TO]->(:Entity {id: $campaign_id}) "
                f"OR {self.SHARED_ENTITY_PREDICATE})"
            )
            params["campaign_id"] = campaign_id
            params["scoped_types"] = list(self.CAMPAIGN_SCOPED_TYPES)

        if entity_types:
            cypher = f"""
            MATCH (e:Entity)
            WHERE e.entity_type IN $types
              AND (toLower(e.name) CONTAINS toLower($query)
                   OR toLower(e.description) CONTAINS toLower($query))
              {campaign_filter}
            RETURN e
            ORDER BY CASE WHEN toLower(e.name) STARTS WITH toLower($query) THEN 0 ELSE 1 END
            LIMIT $limit
            """
            params["types"] = entity_types
        else:
            cypher = f"""
            MATCH (e:Entity)
            WHERE (toLower(e.name) CONTAINS toLower($query)
               OR toLower(e.description) CONTAINS toLower($query))
              {campaign_filter}
            RETURN e
            ORDER BY CASE WHEN toLower(e.name) STARTS WITH toLower($query) THEN 0 ELSE 1 END
            LIMIT $limit
            """

        with neo4j_session() as session:
            # Pass params as the positional `parameters` dict, not **kwargs.
            # Session.run's own signature is run(query, parameters=None, **kw), so a
            # params key named "query" (or "parameters"/"timeout"/"database") collides
            # with it and raises TypeError before any Cypher executes.
            result = session.run(cypher, params)
            return [dict(record["e"]) for record in result]

    def get_entity_context(
        self,
        entity_id: str,
        max_hops: int = 2,
    ) -> dict:
        """Get an entity with its full context (neighbors, relationships).

        Useful for RAG context building.

        Args:
            entity_id: Entity ID
            max_hops: How far to traverse

        Returns:
            Entity with its context
        """
        entity = self.get_entity(entity_id)
        if not entity:
            return None

        neighbors = self.get_neighbors(entity_id, max_hops=max_hops)

        return {
            "entity": entity,
            "neighbors": neighbors,
            "total_connections": len(neighbors),
        }

    def get_campaign_summary(self) -> dict:
        """Get a summary of the campaign knowledge graph.

        Returns:
            Summary statistics
        """
        query = """
        MATCH (e:Entity)
        RETURN e.entity_type as type, count(*) as count
        ORDER BY count DESC
        """

        with neo4j_session() as session:
            result = session.run(query)
            type_counts = {record["type"]: record["count"] for record in result}

        rel_query = """
        MATCH ()-[r]->()
        RETURN type(r) as type, count(*) as count
        ORDER BY count DESC
        """

        with neo4j_session() as session:
            result = session.run(rel_query)
            rel_counts = {record["type"]: record["count"] for record in result}

        return {
            "entity_counts": type_counts,
            "relationship_counts": rel_counts,
            "total_entities": sum(type_counts.values()),
            "total_relationships": sum(rel_counts.values()),
        }

    def get_full_graph(
        self,
        entity_types: list[str] | None = None,
        limit: int = 200,
        campaign_id: str | None = None,
    ) -> dict:
        """Get the full graph data for visualization.

        Args:
            entity_types: Optional filter by entity types.
            limit: Maximum number of nodes.
            campaign_id: Optional campaign ID to scope results.

        Returns:
            Dict with nodes and links for graph visualization.
        """
        # Build campaign scope filter
        campaign_filter = ""
        params: dict = {"limit": limit}
        if campaign_id:
            campaign_filter = (
                "AND ((e)-[:BELONGS_TO]->(:Entity {id: $campaign_id}) "
                f"OR {self.SHARED_ENTITY_PREDICATE})"
            )
            params["campaign_id"] = campaign_id
            params["scoped_types"] = list(self.CAMPAIGN_SCOPED_TYPES)

        # Get all nodes
        if entity_types:
            node_query = f"""
            MATCH (e:Entity)
            WHERE e.entity_type IN $types {campaign_filter}
            RETURN e
            LIMIT $limit
            """
            params["types"] = entity_types
        else:
            if campaign_id:
                node_query = f"""
                MATCH (e:Entity)
                WHERE 1=1 {campaign_filter}
                RETURN e
                LIMIT $limit
                """
            else:
                node_query = """
                MATCH (e:Entity)
                RETURN e
                LIMIT $limit
                """

        with neo4j_session() as session:
            result = session.run(node_query, params)
            nodes = [dict(record["e"]) for record in result]

        # Get node IDs for filtering relationships
        node_ids = {n["id"] for n in nodes}

        # Get all relationships between these nodes
        link_query = """
        MATCH (source:Entity)-[r]->(target:Entity)
        WHERE source.id IN $node_ids AND target.id IN $node_ids
        RETURN source.id as source, target.id as target, type(r) as type,
               properties(r) as properties
        """

        with neo4j_session() as session:
            result = session.run(link_query, node_ids=list(node_ids))
            links = [
                {
                    "source": record["source"],
                    "target": record["target"],
                    "type": record["type"],
                    "properties": record["properties"],
                }
                for record in result
            ]

        return {
            "nodes": nodes,
            "links": links,
            "node_count": len(nodes),
            "link_count": len(links),
        }

    # ===================
    # Player Operations
    # ===================

    # THE THREE FUNCTIONS BELOW ARE DEAD AND LEFT ON PURPOSE (spec
    # 2026-09-10-player-characters-design.md §7): they sit on the old
    # `entity_type:'PLAYER'` entity shape, a separate cleanup from the
    # PLAYS_AS character apparatus deleted alongside them. Zero callers
    # outside this file. Do not build against them -- seats are
    # `(:Player)-[:PLAYS_IN]->(:Campaign)` in backend/campaign/roles.py.

    def create_player(
        self,
        name: str,
        email: str | None = None,
        discord_id: str | None = None,
        player_id: str | None = None,
    ) -> dict:
        """Create a new player entity.

        Args:
            name: Player's name.
            email: Optional email address.
            discord_id: Optional Discord ID.
            player_id: Optional custom ID.

        Returns:
            Created player entity.
        """
        return self.create_entity(
            name=name,
            entity_type=EntityType.PLAYER,
            entity_id=player_id or f"player_{name.lower().replace(' ', '_')}",
            properties={
                "email": email,
                "discord_id": discord_id,
                "joined_at": datetime.utcnow().isoformat(),
            },
        )

    def list_players(self, campaign_id: str | None = None) -> list[dict]:
        """List all players, optionally filtered by campaign.

        Args:
            campaign_id: Optional campaign to filter by.

        Returns:
            List of player entities.
        """
        if campaign_id:
            query = """
            MATCH (p:Entity {entity_type: 'PLAYER'})-[:BELONGS_TO]->(c:Entity {id: $campaign_id})
            RETURN p
            ORDER BY p.name
            """
            with neo4j_session() as session:
                result = session.run(query, campaign_id=campaign_id)
                return [dict(record["p"]) for record in result]
        else:
            return self.list_entities(entity_type="PLAYER")

    def add_player_to_campaign(self, player_id: str, campaign_id: str) -> dict:
        """Add a player to a campaign.

        Args:
            player_id: Player's ID.
            campaign_id: Campaign's ID.

        Returns:
            Relationship info.
        """
        return self.create_relationship(
            source_id=player_id,
            target_id=campaign_id,
            relationship_type=RelationshipType.BELONGS_TO,
        )

    def create_campaign(
        self,
        name: str,
        setting: str | None = None,
        description: str | None = None,
        campaign_id: str | None = None,
        world_description: str | None = None,
        theme: str | None = None,
        rule_system: str = "D&D 5e",
        level_range: str | None = None,
        house_rules: str | None = None,
        allowed_sources: str | None = None,
        premise: str | None = None,
        current_story_arc: str | None = None,
        dm_notes: str | None = None,
    ) -> dict:
        """Create a new campaign.

        Args:
            name: Campaign name.
            setting: Campaign setting (e.g., "Forgotten Realms").
            description: Campaign description.
            campaign_id: Optional custom ID.
            world_description: Broader world/setting description.
            theme: Campaign theme (e.g., "dark fantasy").
            rule_system: Rule system (default "D&D 5e").
            level_range: Level range (e.g., "1-10").
            house_rules: Custom rules text.
            allowed_sources: Allowed sourcebooks.
            premise: Campaign synopsis.
            current_story_arc: Current narrative arc.
            dm_notes: Private DM notes.

        Returns:
            Created campaign entity.
        """
        props = {
            "setting": setting,
            "start_date": datetime.utcnow().isoformat(),
            "status": "active",
            "rule_system": rule_system,
        }
        # Add optional fields
        for key, value in {
            "world_description": world_description,
            "theme": theme,
            "level_range": level_range,
            "house_rules": house_rules,
            "allowed_sources": allowed_sources,
            "premise": premise,
            "current_story_arc": current_story_arc,
            "dm_notes": dm_notes,
        }.items():
            if value is not None:
                props[key] = value

        return self.create_entity(
            name=name,
            entity_type=EntityType.CAMPAIGN,
            description=description,
            entity_id=campaign_id or f"campaign_{name.lower().replace(' ', '_')}",
            properties=props,
        )

    def list_campaigns(self) -> list[dict]:
        """List all campaigns with player counts.

        Returns:
            List of campaign entities with player_count.
        """
        query = """
        MATCH (c:Entity {entity_type: 'CAMPAIGN'})
        OPTIONAL MATCH (p:Entity {entity_type: 'PLAYER'})-[:BELONGS_TO]->(c)
        RETURN c, count(p) as player_count
        ORDER BY c.name
        """
        with neo4j_session() as session:
            result = session.run(query)
            campaigns = []
            for record in result:
                campaign = dict(record["c"])
                campaign["player_count"] = record["player_count"]
                campaigns.append(campaign)
            return campaigns

    def get_campaign(self, campaign_id: str) -> dict | None:
        """Get a single campaign with player count.

        Args:
            campaign_id: Campaign entity ID.

        Returns:
            Campaign dict with player_count, or None.
        """
        query = """
        MATCH (c:Entity {id: $id, entity_type: 'CAMPAIGN'})
        OPTIONAL MATCH (p:Entity {entity_type: 'PLAYER'})-[:BELONGS_TO]->(c)
        RETURN c, count(p) as player_count
        """
        with neo4j_session() as session:
            result = session.run(query, id=campaign_id)
            record = result.single()
            if not record or not record["c"]:
                return None
            campaign = dict(record["c"])
            campaign["player_count"] = record["player_count"]
            return campaign

    def update_campaign(self, campaign_id: str, updates: dict) -> dict | None:
        """Update a campaign's fields.

        Args:
            campaign_id: Campaign entity ID.
            updates: Fields to update.

        Returns:
            Updated campaign dict, or None if not found.
        """
        result = self.update_entity(campaign_id, updates)
        if result:
            return self.get_campaign(campaign_id)
        return None

    def create_session(
        self,
        campaign_id: str,
        session_number: int,
        name: str | None = None,
        date: str | None = None,
        summary: str | None = None,
    ) -> dict:
        """Create a new session for a campaign.

        Args:
            campaign_id: Campaign's ID.
            session_number: Session number.
            name: Optional session name/title.
            date: Session date.
            summary: Session summary.

        Returns:
            Created session entity.
        """
        session_name = name or f"Session {session_number}"
        session = self.create_entity(
            name=session_name,
            entity_type=EntityType.SESSION,
            description=summary,
            entity_id=f"{campaign_id}_session_{session_number}",
            properties={
                "campaign_id": campaign_id,
                "session_number": session_number,
                "date": date or datetime.utcnow().isoformat(),
            },
        )

        # Link session to campaign
        self.create_relationship(
            source_id=session["id"],
            target_id=campaign_id,
            relationship_type=RelationshipType.BELONGS_TO,
        )

        return session
