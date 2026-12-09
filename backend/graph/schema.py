"""Knowledge graph schema definitions for D&D campaigns."""

from enum import StrEnum

from backend.core.config import settings


class EntityType(StrEnum):
    """Types of entities in the campaign knowledge graph."""

    PLAYER = "PLAYER"  # Real human players
    PC = "PC"  # Player Characters
    NPC = "NPC"  # Non-Player Characters
    LOCATION = "LOCATION"  # Places
    ITEM = "ITEM"  # Objects, weapons, artifacts
    MONSTER = "MONSTER"  # Creatures and enemies
    FACTION = "FACTION"  # Organizations
    QUEST = "QUEST"  # Quests and objectives
    EVENT = "EVENT"  # Significant happenings
    SESSION = "SESSION"  # Game session metadata
    CAMPAIGN = "CAMPAIGN"  # Campaign container
    SPELL = "SPELL"  # Spell definitions
    CLASS = "CLASS"  # Character classes
    RACE = "RACE"  # Character races
    RULE = "RULE"  # Game rules
    LORE = "LORE"  # World lore
    SETTING = "SETTING"  # Campaign settings
    SHOP = "SHOP"  # Shops and merchants


class LocationSubtype(StrEnum):
    """Where a LOCATION sits in the spatial hierarchy.

    An additional label: `:LOCATION` stays on every place. A place wears at most
    one rung. SITE and AREA are derived from the book's keys (`KEYED_HEADING`);
    the rest are hand-authored. No default: unclassified must stay visible.
    """

    REGION = "REGION"  # A land or domain -- Barovia
    SETTLEMENT = "SETTLEMENT"  # Village, town, city
    SITE = "SITE"  # A discrete building or landmark -- a top-level key
    AREA = "AREA"  # A room or sub-area within a site -- a suffixed key
    WILD = "WILD"  # Wilderness, roads, passes


class RelationshipType(StrEnum):
    """Types of relationships between entities."""

    # Spatial
    LOCATED_IN = "LOCATED_IN"
    CONTAINS = "CONTAINS"
    CONNECTED_TO = "CONNECTED_TO"

    # Social
    KNOWS = "KNOWS"
    ALLIED_WITH = "ALLIED_WITH"
    HOSTILE_TO = "HOSTILE_TO"
    MEMBER_OF = "MEMBER_OF"

    # Ownership
    OWNS = "OWNS"
    GUARDS = "GUARDS"

    # Quest/Narrative
    GAVE_QUEST = "GAVE_QUEST"
    COMPLETED = "COMPLETED"
    OBJECTIVE_AT = "OBJECTIVE_AT"

    # Narrative layer
    SEEKS = "SEEKS"  # Agent -> what it wants; carries a free-text `motive`
    OPPOSES = "OPPOSES"  # Agent -> goal it works against (distinct from HOSTILE_TO)
    IDENTITY_OF = "IDENTITY_OF"  # Persona -> persona; carries `nature`
    RESOLVES_TO = "RESOLVES_TO"  # Canon fan-out a table's draw collapses
    PREREQUISITE_OF = "PREREQUISITE_OF"  # Hard gate
    THREATENS = "THREATENS"  # Standing danger

    # Combat/Events
    KILLED = "KILLED"
    PARTICIPATED_IN = "PARTICIPATED_IN"
    OCCURRED_AT = "OCCURRED_AT"
    OCCURRED_IN = "OCCURRED_IN"

    # Character attributes
    HAS_CLASS = "HAS_CLASS"  # PC/NPC -> Class
    HAS_RACE = "HAS_RACE"  # PC/NPC -> Race
    HAS_SUBCLASS = "HAS_SUBCLASS"  # PC/NPC -> Subclass
    WIELDS = "WIELDS"  # PC/NPC -> Weapon/Item (equipped)
    SERVES = "SERVES"  # NPC -> NPC/Faction (loyalty/service)
    RELATED_TO = "RELATED_TO"  # Family/blood relation
    TRAVELED_TO = "TRAVELED_TO"  # Character -> Location (visited)

    # Reference
    INSTANCE_OF = "INSTANCE_OF"

    # Player/Campaign
    PLAYS = "PLAYS"  # Player -> PC they play; `active` marks the current one
    ATTENDED = "ATTENDED"  # Player -> Session
    BELONGS_TO = "BELONGS_TO"  # Player/PC -> Campaign
    ENEMY_OF = "ENEMY_OF"  # General enmity

    # NPC Discord interactions
    CONTROLLED_BY = "CONTROLLED_BY"  # Discord bot -> NPC
    IN_COMBAT_WITH = "IN_COMBAT_WITH"  # NPC <-> Combatant
    LAST_SPOKE_TO = "LAST_SPOKE_TO"  # NPC -> PC/Player


class Layer(StrEnum):
    """A surface of the graph. Edges carry exactly one, or none."""

    SPATIAL = "spatial"
    SOCIAL = "social"
    NARRATIVE = "narrative"


# Total over RelationshipType (tests assert it); None means "not a surface".
LAYER_MAP: dict[RelationshipType, Layer | None] = {
    # Spatial
    RelationshipType.LOCATED_IN: Layer.SPATIAL,
    RelationshipType.CONTAINS: Layer.SPATIAL,
    RelationshipType.CONNECTED_TO: Layer.SPATIAL,
    RelationshipType.TRAVELED_TO: Layer.SPATIAL,
    # Social
    RelationshipType.KNOWS: Layer.SOCIAL,
    RelationshipType.ALLIED_WITH: Layer.SOCIAL,
    RelationshipType.HOSTILE_TO: Layer.SOCIAL,
    RelationshipType.ENEMY_OF: Layer.SOCIAL,
    RelationshipType.MEMBER_OF: Layer.SOCIAL,
    RelationshipType.SERVES: Layer.SOCIAL,
    RelationshipType.RELATED_TO: Layer.SOCIAL,
    RelationshipType.OWNS: Layer.SOCIAL,
    RelationshipType.GUARDS: Layer.SOCIAL,
    RelationshipType.WIELDS: Layer.SOCIAL,
    # Narrative
    RelationshipType.SEEKS: Layer.NARRATIVE,
    RelationshipType.OPPOSES: Layer.NARRATIVE,
    RelationshipType.RESOLVES_TO: Layer.NARRATIVE,
    RelationshipType.PREREQUISITE_OF: Layer.NARRATIVE,
    RelationshipType.IDENTITY_OF: Layer.NARRATIVE,
    RelationshipType.THREATENS: Layer.NARRATIVE,
    RelationshipType.GAVE_QUEST: Layer.NARRATIVE,
    RelationshipType.COMPLETED: Layer.NARRATIVE,
    RelationshipType.OBJECTIVE_AT: Layer.NARRATIVE,
    # Structural: plane-linking, character sheet, runtime, campaign history
    RelationshipType.INSTANCE_OF: None,
    RelationshipType.BELONGS_TO: None,
    RelationshipType.PLAYS: None,
    RelationshipType.ATTENDED: None,
    RelationshipType.HAS_CLASS: None,
    RelationshipType.HAS_RACE: None,
    RelationshipType.HAS_SUBCLASS: None,
    RelationshipType.CONTROLLED_BY: None,
    RelationshipType.IN_COMBAT_WITH: None,
    RelationshipType.LAST_SPOKE_TO: None,
    RelationshipType.KILLED: None,
    RelationshipType.PARTICIPATED_IN: None,
    RelationshipType.OCCURRED_AT: None,
    RelationshipType.OCCURRED_IN: None,
}

# Types a source book can describe; runtime and mechanical types are excluded on purpose.
CANON_ENTITY_TYPES: frozenset[EntityType] = frozenset({
    EntityType.LOCATION,
    EntityType.NPC,
    EntityType.MONSTER,
    EntityType.FACTION,
    EntityType.ITEM,
    EntityType.LORE,
    EntityType.EVENT,
    EntityType.QUEST,
    EntityType.SETTING,
})

# Rungs the book's keys decide (unsuffixed key = building, suffixed = room). Split
# here so the seed validator and the writer's deriver cannot disagree.
DERIVED_LOCATION_SUBTYPES: frozenset[LocationSubtype] = frozenset({
    LocationSubtype.SITE,
    LocationSubtype.AREA,
})

AUTHORED_LOCATION_SUBTYPES: frozenset[LocationSubtype] = (
    frozenset(LocationSubtype) - DERIVED_LOCATION_SUBTYPES
)

# Additional label on the few ITEMs the campaign turns on; hand-authored in
# `canon/seeds/location-subtypes.yaml`. Mundane items get no label.
ARTIFACT_LABEL = "Artifact"

#: Apparatus, not claims, so no `plane` (which says who asserts a thing: book or DM).
#: Named so plane-scoped reads exclude them knowingly.
APPARATUS_LABELS = frozenset(
    {"SessionMemory", "Player", "Session", "Asset", "Map", "Sitting", "Vitals", "SheetChange",
     "SoloSession", "SoloEvent"}
)

#: Every label a campaign mints, so every label `delete_campaign` must sweep.
#: The sweep and its test both iterate this set.
CAMPAIGN_OWNED_LABELS: tuple[str, ...] = (
    "SessionMemory",
    "Player",
    "Session",
    "Asset",
    "Map",
    "Sitting",
    "Vitals",
    "SheetChange",
    "SoloSession",
    "SoloEvent",
)

#: Set False when no section names an entity (it has no mention); absent otherwise.
#: Never True: the mention itself is the proof. `lookup` returns it so reads can tell.
NAMED_BY_BOOK = "named_by_book"

# The narrative spine, and the mention triangle hanging off it.
#
#   (:Book)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(:Section)
#   (:Section)-[:DESCRIBES]->(:Entity:LOCATION)
#   (:Entity)<-[:REFERS_TO]-(:Mention)-[:IN_SECTION]->(:Section)
#   (:Entity)<-[:ALIAS_OF]-(:Alias)<-[:USES_ALIAS]-(:Mention)
#   (:Mention)-[:CO_OCCURS_WITH]->(:Entity)
#
# Bare strings, not `RelationshipType`: none joins two entities or is model-proposed.
BOOK_LABEL = "Book"
CHAPTER_LABEL = "Chapter"
SECTION_LABEL = "Section"
MENTION_LABEL = "Mention"
#: One global node per surface form. An entity's canonical name is always one too,
#: so resolving a name is one traversal.
ALIAS_LABEL = "Alias"

HAS_CHAPTER = "HAS_CHAPTER"
HAS_SECTION = "HAS_SECTION"
#: No `chapter_slug`: a name is not a claim any one chapter owns.
ALIAS_OF = "ALIAS_OF"
#: Which spelling the book used at this mention (itself story information).
USES_ALIAS = "USES_ALIAS"
#: A keyed section is the place it names. Range is :LOCATION only (some keys are items).
DESCRIBES = "DESCRIBES"
REFERS_TO = "REFERS_TO"
IN_SECTION = "IN_SECTION"
#: Another entity named in the mention's sentence (`backend/canon/cooccurrence.py`).
#: Computed, so no `status`; a shared sentence is a fact, not a typed relationship.
CO_OCCURS_WITH = "CO_OCCURS_WITH"

# Directional gloss for every type the extractor is offered (`layer_vocabulary`):
# a bare name like OWNS does not say which endpoint is the owner.
RELATIONSHIP_GLOSS: dict[RelationshipType, str] = {
    RelationshipType.CONNECTED_TO: "A CONNECTED_TO B - a route or passage joins A and B.",
    RelationshipType.CONTAINS: (
        "A CONTAINS B - B sits inside A. A is the larger, containing place."
    ),
    RelationshipType.LOCATED_IN: (
        "A LOCATED_IN B - A sits inside B. B is the larger, containing place."
    ),
    RelationshipType.TRAVELED_TO: "A TRAVELED_TO B - A journeyed to B.",
    RelationshipType.ALLIED_WITH: "A ALLIED_WITH B - A and B are allies.",
    RelationshipType.ENEMY_OF: "A ENEMY_OF B - A is a standing enemy of B.",
    RelationshipType.GUARDS: (
        "A GUARDS B - A keeps B confined, protected, or watched over."
    ),
    RelationshipType.HOSTILE_TO: "A HOSTILE_TO B - A is presently hostile toward B.",
    RelationshipType.KNOWS: "A KNOWS B - A is acquainted with B.",
    RelationshipType.MEMBER_OF: (
        "A MEMBER_OF B - A belongs to the group B. B is the group."
    ),
    RelationshipType.OWNS: (
        "A OWNS B - A is the owner or proprietor of B. A is the owner."
    ),
    RelationshipType.RELATED_TO: (
        "A RELATED_TO B - A and B are kin: parent, child, sibling, cousin, uncle, "
        "nephew. Family ties ONLY."
    ),
    RelationshipType.SERVES: (
        "A SERVES B - A works for or is subordinate to B. B is the master."
    ),
    RelationshipType.WIELDS: "A WIELDS B - A carries or uses the item B.",
    RelationshipType.COMPLETED: "A COMPLETED B - A finished the quest B.",
    RelationshipType.GAVE_QUEST: (
        "A GAVE_QUEST B - A asks the party to undertake quest B. A is the giver, "
        "B is the quest."
    ),
    RelationshipType.IDENTITY_OF: (
        "A IDENTITY_OF B - A and B are the SAME being under two names or two lives: "
        "a reincarnation, a soul reborn, a secret alias. NOT for family relationships."
    ),
    RelationshipType.OBJECTIVE_AT: (
        "A OBJECTIVE_AT B - quest A is pursued or completed at place B."
    ),
    RelationshipType.OPPOSES: "A OPPOSES B - A works against B's goals.",
    RelationshipType.PREREQUISITE_OF: "A PREREQUISITE_OF B - A must happen before B can.",
    RelationshipType.RESOLVES_TO: "A RESOLVES_TO B - the outcome of A is B.",
    RelationshipType.SEEKS: "A SEEKS B - A wants to obtain, reach, or accomplish B.",
    RelationshipType.THREATENS: "A THREATENS B - A endangers B.",
}

# Shorthands for the domain/range table below, so widening "what can act" is one edit.
_ANIMATE: frozenset[EntityType] = frozenset({EntityType.NPC, EntityType.MONSTER})
# A FACTION acts but has no body.
_AGENT: frozenset[EntityType] = _ANIMATE | {EntityType.FACTION}
_PHYSICAL: frozenset[EntityType] = _ANIMATE | {EntityType.ITEM, EntityType.LOCATION}
# What one thing can sit inside: a coin may sit in a chest as well as in a room.
_CONTAINER: frozenset[EntityType] = frozenset({EntityType.LOCATION, EntityType.ITEM})

# `(domain, range)` for source and target of every type the extractor is offered
# (same set as RELATIONSHIP_GLOSS; tests assert totality). RELATED_TO is NPC-only to
# keep it distinct from IDENTITY_OF; RESOLVES_TO takes ITEM (Tarokka item -> place).
RELATIONSHIP_DOMAIN_RANGE: dict[
    RelationshipType, tuple[frozenset[EntityType], frozenset[EntityType]]
] = {
    # Spatial
    RelationshipType.CONNECTED_TO: (
        frozenset({EntityType.LOCATION}),
        frozenset({EntityType.LOCATION}),
    ),
    RelationshipType.CONTAINS: (_CONTAINER, _PHYSICAL),
    RelationshipType.LOCATED_IN: (_PHYSICAL | {EntityType.FACTION}, _CONTAINER),
    RelationshipType.TRAVELED_TO: (_AGENT, frozenset({EntityType.LOCATION})),
    # Social
    RelationshipType.ALLIED_WITH: (_AGENT, _AGENT),
    RelationshipType.ENEMY_OF: (_AGENT, _AGENT),
    RelationshipType.GUARDS: (_AGENT, _PHYSICAL),
    RelationshipType.HOSTILE_TO: (_AGENT, _AGENT),
    RelationshipType.KNOWS: (_ANIMATE, _ANIMATE),
    RelationshipType.MEMBER_OF: (_ANIMATE, frozenset({EntityType.FACTION})),
    RelationshipType.OWNS: (_AGENT, frozenset({EntityType.ITEM, EntityType.LOCATION})),
    RelationshipType.RELATED_TO: (
        frozenset({EntityType.NPC}),
        frozenset({EntityType.NPC}),
    ),
    RelationshipType.SERVES: (_ANIMATE, _AGENT),
    RelationshipType.WIELDS: (_ANIMATE, frozenset({EntityType.ITEM})),
    # Narrative
    RelationshipType.COMPLETED: (_AGENT, frozenset({EntityType.QUEST})),
    RelationshipType.GAVE_QUEST: (_AGENT, frozenset({EntityType.QUEST})),
    RelationshipType.IDENTITY_OF: (_ANIMATE, _ANIMATE),
    RelationshipType.OBJECTIVE_AT: (
        frozenset({EntityType.QUEST}),
        frozenset({EntityType.LOCATION}),
    ),
    RelationshipType.OPPOSES: (_AGENT, _AGENT),
    RelationshipType.PREREQUISITE_OF: (
        frozenset({EntityType.QUEST, EntityType.EVENT}),
        frozenset({EntityType.QUEST, EntityType.EVENT}),
    ),
    RelationshipType.RESOLVES_TO: (
        frozenset({EntityType.ITEM, EntityType.QUEST, EntityType.EVENT}),
        frozenset({EntityType.LOCATION, EntityType.NPC, EntityType.ITEM}),
    ),
    RelationshipType.SEEKS: (
        _AGENT,
        _PHYSICAL | {EntityType.QUEST, EntityType.LORE},
    ),
    RelationshipType.THREATENS: (_AGENT, _PHYSICAL | {EntityType.FACTION}),
}

# Type pairs that contradict on the same ORDERED pair (A CONTAINS B with B LOCATED_IN A
# is a normal inverse). Contradiction only, not rarity: a betrayal arc makes
# ALLIED_WITH and HOSTILE_TO both true, and edges carry no time.
MUTUALLY_EXCLUSIVE: frozenset[frozenset[RelationshipType]] = frozenset(
    {
        # One being under two names cannot also be its own kin.
        frozenset({RelationshipType.IDENTITY_OF, RelationshipType.RELATED_TO}),
        # Mutual containment: A holds B and A is inside B.
        frozenset({RelationshipType.CONTAINS, RelationshipType.LOCATED_IN}),
    }
)

# Campaign edges of these types shadow canon edges of the same type from the same
# source (the Tarokka draw collapses canon's fan-out to one).
RESOLVABLE_TYPES: set[RelationshipType] = {RelationshipType.RESOLVES_TO}


# Schema definition for Neo4j constraints and indexes
GRAPH_SCHEMA = {
    "constraints": [
        "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE",
        # The spine MERGEs sections on the slug; a duplicate would split a chapter.
        "CREATE CONSTRAINT chapter_slug IF NOT EXISTS FOR (c:Chapter) REQUIRE c.slug IS UNIQUE",
        "CREATE CONSTRAINT book_slug IF NOT EXISTS FOR (b:Book) REQUIRE b.slug IS UNIQUE",
        # `cos:<chapter>#<index>`: headings repeat within a chapter.
        "CREATE CONSTRAINT section_id IF NOT EXISTS FOR (s:Section) REQUIRE s.id IS UNIQUE",
        # `<entity>@<section>`, so a re-scan MERGEs rather than doubling.
        "CREATE CONSTRAINT mention_id IF NOT EXISTS FOR (m:Mention) REQUIRE m.id IS UNIQUE",
        # Keyed on surface form: curly and straight apostrophes are two nodes on purpose.
        "CREATE CONSTRAINT alias_name IF NOT EXISTS FOR (a:Alias) REQUIRE a.name IS UNIQUE",
        # Racing MERGEs can both miss; the constraint guarantees one account per email.
        "CREATE CONSTRAINT account_email IF NOT EXISTS FOR (a:Account) REQUIRE a.email IS UNIQUE",
        # Same idiom: the constraint is what makes an invite code single-use under races.
        "CREATE CONSTRAINT invite_claim_code IF NOT EXISTS "
        "FOR (c:InviteClaim) REQUIRE c.code IS UNIQUE",
        "CREATE CONSTRAINT solo_session_id IF NOT EXISTS "
        "FOR (s:SoloSession) REQUIRE s.id IS UNIQUE",
        "CREATE CONSTRAINT solo_event_id IF NOT EXISTS FOR (e:SoloEvent) REQUIRE e.id IS UNIQUE",
    ],
    "indexes": [
        "CREATE INDEX entity_name IF NOT EXISTS FOR (e:Entity) ON (e.name)",
        "CREATE INDEX entity_type IF NOT EXISTS FOR (e:Entity) ON (e.entity_type)",
        "CREATE FULLTEXT INDEX entity_search IF NOT EXISTS FOR (e:Entity) "
        "ON EACH [e.name, e.description, e.aliases]",
        # NPC Discord indexes
        "CREATE INDEX npc_discord_active IF NOT EXISTS FOR (e:Entity) ON (e.discord_active)",
        "CREATE INDEX npc_discord_app_id IF NOT EXISTS FOR (e:Entity) "
        "ON (e.discord_application_id)",
        # Canon/campaign resolver indexes
        "CREATE INDEX entity_plane IF NOT EXISTS FOR (e:Entity) ON (e.plane)",
        "CREATE INDEX entity_canon_id IF NOT EXISTS FOR (e:Entity) ON (e.canon_id)",
        # Chapter replace scopes every delete on `chapter_slug`.
        "CREATE INDEX mention_chapter IF NOT EXISTS FOR (m:Mention) ON (m.chapter_slug)",
        "CREATE INDEX section_chapter IF NOT EXISTS FOR (s:Section) ON (s.chapter_slug)",
        # Every name lookup resolves on `normalized`.
        "CREATE INDEX alias_normalized IF NOT EXISTS FOR (a:Alias) ON (a.normalized)",
        # Last-resort fallback for questions that describe rather than name. Never
        # blended with alias hits: an alias match is a fact, a Lucene score a guess.
        "CREATE FULLTEXT INDEX section_text IF NOT EXISTS "
        "FOR (s:Section) ON EACH [s.heading, s.text]",
        "CREATE VECTOR INDEX section_embedding IF NOT EXISTS FOR (s:Section) ON (s.embedding) "
        "OPTIONS {indexConfig: {`vector.dimensions`: "
        f"{settings.local_embedding_dimensions}, `vector.similarity_function`: 'cosine'}}}}",
    ],
}
