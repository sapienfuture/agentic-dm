"""Write one chapter's canon candidates into Neo4j, atomically.

`plan_write` is pure (candidates in, nodes/edges and drop counts out), so every filter
is testable without a database. `write_chapter` runs the plan in ONE transaction: the
loop treats any chapter with a node as done, so a half-committed chapter would stay
truncated forever.

Canon plane only. Campaign play layered on these nodes is never deleted here, which is
why `--replace` refuses rather than reaching for DETACH DELETE.
"""

import logging

from neo4j.exceptions import Neo4jError

from backend.canon.aliases import WriteAlias, write_aliases
from backend.canon.cooccurrence import (
    CoOccurrence,
    co_occurrence_counts,
    plan_co_occurrences,
    widest_sentence,
)
from backend.canon.ids import CANON_PLANE
from backend.canon.spine import (
    ChapterSpine,
    EntityNames,
    WriteMention,
    mention_counts,
    scan_mentions,
)
from backend.canon.write_types import (
    LOCATION_SUBTYPE_LABELS,
    WriteEdge,
    WriteNode,
)
from backend.graph.schema import (
    ALIAS_LABEL,
    ALIAS_OF,
    CO_OCCURS_WITH,
    DESCRIBES,
    GRAPH_SCHEMA,
    HAS_CHAPTER,
    HAS_SECTION,
    IN_SECTION,
    REFERS_TO,
    USES_ALIAS,
)

logger = logging.getLogger(__name__)

#: Neo4j's already-exists schema errors: expected on reruns, the only ones ignored.
_SCHEMA_EXISTS_CODES = frozenset(
    {
        "Neo.ClientError.Schema.ConstraintAlreadyExists",
        "Neo.ClientError.Schema.IndexAlreadyExists",
        "Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists",
    }
)


class ChapterAlreadyWritten(Exception):
    """The chapter already has canon nodes and `--replace` was not asked for.

    Gate G6: overwriting canon a human may have reviewed is a decision, not a default.
    """

    def __init__(self, chapter_slug: str, nodes: int) -> None:
        super().__init__(
            f"{chapter_slug} already has {nodes} canon node(s); "
            "pass --replace to delete them and write fresh"
        )
        self.chapter_slug = chapter_slug
        self.nodes = nodes


class CampaignDataAttached(Exception):
    """A `--replace` would have to delete something outside the canon plane.

    Forcing it means DETACH DELETE, taking campaign play with it; refusing keeps
    "never delete anything outside plane='canon'" true.
    """

    def __init__(
        self, chapter_slug: str, relationships: int, campaigns: tuple[str, ...] = ()
    ) -> None:
        whose = (
            f" It is in the running order of: {', '.join(campaigns)}." if campaigns else ""
        )
        fix = (
            " Re-seeding a campaign destroys every insertion, skip and move in it, so this "
            "is never done for you: run `reconcile_chain` after re-writing the chapter."
            if campaigns
            else " Resolve by hand."
        )
        super().__init__(
            f"refusing to replace {chapter_slug}: {relationships} relationship(s) outside this "
            "chapter's canon plane are attached to its nodes. Deleting them would destroy "
            f"campaign data.{whose}{fix}"
        )
        self.chapter_slug = chapter_slug
        self.relationships = relationships
        self.campaigns = campaigns


def ensure_schema(session) -> None:
    """Create the constraints and indexes `GRAPH_SCHEMA` declares.

    Runs before, not inside, the write: Neo4j schema changes cannot share a write
    transaction. Only already-exists errors are silent; anything else is logged, never
    swallowed.
    """
    for statement in [*GRAPH_SCHEMA["constraints"], *GRAPH_SCHEMA["indexes"]]:
        try:
            session.run(statement)
        except Neo4jError as exc:
            if (exc.code or "") in _SCHEMA_EXISTS_CODES:
                continue
            logger.warning("schema statement failed: %s -- %s", statement, exc)


#: Every canon node this chapter's write owns: those its `:Mention`s refer to, union
#: those its ontology edges (`r.chapter_slug`) touch. Neither arm alone is enough.
#: Not total: a node with neither is missed, so `--replace` leaves it and the next
#: write MERGEs onto it. Minting an evidence-free mention would be worse.
_CHAPTER_ENTITIES = f"""
CALL () {{
    MATCH (:Mention {{plane:$plane, chapter_slug:$slug}})-[:{REFERS_TO}]->(e:Entity)
    WHERE e.plane = $plane
    RETURN e
  UNION
    MATCH (e:Entity {{plane:$plane}})-[r]-(:Entity)
    WHERE r.plane = $plane AND r.chapter_slug = $slug
    RETURN e
}}
WITH DISTINCT e AS n
"""


def count_canon_nodes(session, chapter_slug: str) -> int:
    """How many canon nodes this chapter's write owns. The loop's own predicate."""
    record = session.run(
        _CHAPTER_ENTITIES + "RETURN count(n) AS c",
        {"slug": chapter_slug, "plane": CANON_PLANE},
    ).single()
    return record["c"] if record else 0


def count_mentions(session, chapter_slug: str) -> int:
    """How many `:Mention` nodes this chapter holds."""
    record = session.run(
        "MATCH (m:Mention {plane:$plane, chapter_slug:$slug}) RETURN count(m) AS c",
        {"slug": chapter_slug, "plane": CANON_PLANE},
    ).single()
    return record["c"] if record else 0


#: The chapters a canon node belongs to, by the same two records as
#: `_CHAPTER_ENTITIES`; pattern comprehensions so it can hang off a bound `n`.
_CHAPTERS_OF_NODE = f"""
[ (n)<-[:{REFERS_TO}]-(m:Mention) WHERE m.plane = $plane | m.chapter_slug ]
+ [ (n)-[r2]-() WHERE r2.plane = $plane | r2.chapter_slug ]
"""


def _doomed() -> str:
    """This chapter's nodes that no other chapter also owns, bound as `n`."""
    return _CHAPTER_ENTITIES + f"""
    WITH n, [s IN ({_CHAPTERS_OF_NODE}) WHERE s <> $slug] AS others
    WHERE size(others) = 0
    """


def _refuse_attached(tx, chapter_slug: str, scope: dict) -> None:
    """Refuse when anything outside this chapter's canon hangs off what would go."""
    attached = tx.run(
        _doomed()
        + f"""
        MATCH (n)-[r]-()
        WHERE NOT type(r) IN ['{REFERS_TO}', '{DESCRIBES}', '{ALIAS_OF}',
                              '{CO_OCCURS_WITH}']
          AND NOT (r.plane = $plane AND r.chapter_slug = $slug)
        RETURN count(r) AS c
        """,
        scope,
    ).single()["c"]
    if attached:
        raise CampaignDataAttached(chapter_slug, attached)

    # Sections too: a campaign's running order hangs off section nodes, and this
    # refusal names the campaign and the repair instead of a bare driver error.
    chained = tx.run(
        """
        MATCH (:Chapter {slug:$slug})-[:HAS_SECTION]->(s:Section)
        MATCH (s)-[r]-()
        WHERE coalesce(r.plane, $plane) <> $plane
        RETURN count(r) AS c,
               [x IN collect(DISTINCT r.campaign) WHERE x IS NOT NULL] AS campaigns
        """,
        scope,
    ).single()
    if chained and chained["c"]:
        raise CampaignDataAttached(
            chapter_slug, chained["c"], tuple(sorted(chained["campaigns"]))
        )


def _delete_chapter_records(tx, scope: dict) -> int:
    """Edges, mentions and sections. Returns the edge count the plan is compared with."""
    edges = tx.run(
        """
        MATCH ()-[r]->()
        WHERE r.chapter_slug = $slug AND r.plane = $plane
        DELETE r
        RETURN count(r) AS c
        """,
        scope,
    ).single()["c"]
    # Mentions are not counted into `edges` (compared against `written_edges`).
    tx.run("MATCH (m:Mention {plane:$plane, chapter_slug:$slug}) DETACH DELETE m", scope)
    tx.run(
        f"""
        MATCH (:Chapter {{slug:$slug}})-[h:{HAS_SECTION}]->(s:Section)
        OPTIONAL MATCH (s)-[d:{DESCRIBES}]->()
        DELETE h, d
        WITH DISTINCT s
        DELETE s
        """,
        scope,
    )
    return edges


def _delete_owned_nodes(tx, ids: list[str]) -> int:
    """The nodes, after their alias edges; then the aliases nothing answers to any more.

    `DELETE n` is not DETACH. Alias names are collected first so the orphan sweep can
    only reach aliases this delete touched (an `:Alias` is global).
    """
    params = {"ids": ids, "plane": CANON_PLANE}
    orphan_candidates = tx.run(
        f"""
        MATCH (n:Entity {{plane:$plane}})<-[r:{ALIAS_OF}]-(a:{ALIAS_LABEL})
        WHERE n.id IN $ids
        DELETE r
        RETURN collect(DISTINCT a.name) AS names
        """,
        params,
    ).single()["names"]
    nodes = tx.run(
        "MATCH (n:Entity {plane:$plane}) WHERE n.id IN $ids DELETE n RETURN count(n) AS c",
        params,
    ).single()["c"]
    tx.run(
        f"""
        MATCH (a:{ALIAS_LABEL})
        WHERE a.name IN $names AND NOT (a)-[:{ALIAS_OF}]->()
        DETACH DELETE a
        """,
        {"names": orphan_candidates},
    )
    return nodes


def delete_chapter(tx, chapter_slug: str) -> tuple[int, int]:
    """Delete this chapter's canon relationships, and the nodes only it owns.

    Every statement is scoped by `plane` AND `chapter_slug`, so other chapters' canon
    and every campaign's play are untouchable; a node with relationships outside that
    scope is refused (`CampaignDataAttached`), never DETACH DELETEd. Nodes another
    chapter also owns survive. Sections and entities are deleted without DETACH, so an
    unexpected attachment raises and rolls back. A global `:Alias` goes only once
    nothing answers to it. `ALIAS_OF` and `CO_OCCURS_WITH` in the campaign check state
    intent (they carry no `chapter_slug`). Co-occurrences go with their mentions and
    are not counted into `edges`.
    """
    scope = {"slug": chapter_slug, "plane": CANON_PLANE}
    _refuse_attached(tx, chapter_slug, scope)
    # Read BEFORE any delete: deleting the mentions removes half of what identifies them.
    ids = tx.run(_doomed() + "RETURN collect(n.id) AS ids", scope).single()["ids"]
    edges = _delete_chapter_records(tx, scope)
    nodes = _delete_owned_nodes(tx, ids)
    return nodes, edges


def _write_node(tx, node: WriteNode) -> None:
    """MERGE on the id, so a second chapter naming this entity adds no node.

    Labels are interpolated (Cypher cannot parameterize them) but only from the
    ontology allowlists. Type labels union; a hierarchy rung replaces the old rung, and
    the REMOVE runs only when this write has a rung, so a chapter that merely mentions
    a place cannot undo the rung its own chapter set. `:Artifact` is only ever added;
    un-authoring one takes a `--replace`.
    """
    labels = "".join(f":{label}" for label in node.labels)
    clauses = []
    if labels:
        clauses.append(f"SET e{labels}")
    if node.subtype_label:
        superseded = "".join(
            f":{rung}" for rung in sorted(LOCATION_SUBTYPE_LABELS - {node.subtype_label})
        )
        clauses.append(f"REMOVE e{superseded}")
        clauses.append(f"SET e:{node.subtype_label}")
    if node.artifact_label:
        clauses.append(f"SET e:{node.artifact_label}")
    clauses.append("SET e += $props")
    tx.run(
        f"MERGE (e:Entity {{id:$id}}) {' '.join(clauses)}",
        {"id": node.id, "props": node.properties},
    )


def _write_spine(tx, spine: "ChapterSpine") -> None:
    """The document's own skeleton: book, chapter, sections, and their places.

    `(chapter.index, section.index)` is reveal order. The index sits on both `:Chapter`
    (cheap ORDER BY) and `HAS_CHAPTER` (legible in Browser); neither comes from a
    model. `DESCRIBES` MATCHes both endpoints so it never creates a bare place.
    """
    tx.run(
        f"""
        MERGE (b:Book {{slug:$book_slug}})
        SET b.title = $book_title, b.display_name = $book_title, b.plane = $plane
        MERGE (c:Chapter {{slug:$chapter_slug}})
        SET c.title = $chapter_title, c.display_name = $chapter_title,
            c.index = $chapter_index, c.plane = $plane
        MERGE (b)-[h:{HAS_CHAPTER}]->(c)
        SET h.index = $chapter_index
        """,
        {
            "book_slug": spine.book_slug,
            "book_title": spine.book_title,
            "chapter_slug": spine.chapter_slug,
            "chapter_title": spine.chapter_title,
            "chapter_index": spine.chapter_index,
            "plane": CANON_PLANE,
        },
    )
    for section in spine.sections:
        tx.run(
            f"""
            MATCH (c:Chapter {{slug:$chapter_slug}})
            MERGE (s:Section {{id:$id}})
            SET s += $props
            MERGE (c)-[h:{HAS_SECTION}]->(s)
            SET h.index = $index
            """,
            {
                "chapter_slug": spine.chapter_slug,
                "id": section.id,
                "props": section.properties,
                "index": section.index,
            },
        )
    for section_id, location_id in spine.describes:
        written = tx.run(
            f"""
            MATCH (s:Section {{id:$section_id}}), (e:Entity {{id:$location_id}})
            MERGE (s)-[d:{DESCRIBES}]->(e)
            SET d += $props
            RETURN count(d) AS c
            """,
            {
                "section_id": section_id,
                "location_id": location_id,
                "props": {"plane": CANON_PLANE, "chapter_slug": spine.chapter_slug},
            },
        ).single()["c"]
        if not written:
            raise ValueError(f"DESCRIBES endpoint missing: {section_id} -> {location_id}")


def write_chapter_aliases(tx, aliases: "list[WriteAlias]") -> None:
    """Hand-authored spellings. No `chapter_slug`: no chapter owns a name."""

    write_aliases(tx, aliases, plane=CANON_PLANE)


#: Not chapter-scoped: an entity's own name is beyond dispute, `load_seed` nodes included.
_NAMED_ENTITIES = """
MATCH (e:Entity {plane:$plane})
WHERE e.name IS NOT NULL AND trim(e.name) <> ''
RETURN e.id AS id, e.name AS name
"""


def backfill_own_names(tx) -> None:
    """Every canon entity's own name as an `:Alias`. Runs after `delete_chapter`."""

    rows = tx.run(_NAMED_ENTITIES, {"plane": CANON_PLANE})
    write_aliases(tx, [WriteAlias(r["id"], r["name"]) for r in rows], plane=CANON_PLANE)


def write_mention(tx, mention: "WriteMention") -> None:
    """One (entity, section) pair, with the words that say so.

    MERGEd on the composite id so a re-scan updates rather than doubles. Every
    endpoint, aliases included, is MATCHed and a miss raises; `USES_ALIAS` goes last so
    a mention never points at a spelling without its entity.
    """
    written = tx.run(
        f"""
        MATCH (e:Entity {{id:$entity_id}}), (s:Section {{id:$section_id}})
        MERGE (m:Mention {{id:$id}})
        SET m += $props
        MERGE (m)-[:{REFERS_TO}]->(e)
        MERGE (m)-[:{IN_SECTION}]->(s)
        RETURN count(m) AS c
        """,
        {
            "id": mention.id,
            "entity_id": mention.entity_id,
            "section_id": mention.section_id,
            "props": mention.properties,
        },
    ).single()["c"]
    if not written:
        raise ValueError(
            f"mention endpoint missing: {mention.entity_id} in {mention.section_id}"
        )

    for use in mention.uses:
        linked = tx.run(
            f"""
            MATCH (m:Mention {{id:$id}}), (a:{ALIAS_LABEL} {{name:$name}})
            MERGE (m)-[u:{USES_ALIAS}]->(a)
            SET u.occurrences = $occurrences, u.plane = $plane
            RETURN count(u) AS c
            """,
            {
                "id": mention.id,
                "name": use.name,
                "occurrences": use.occurrences,
                "plane": CANON_PLANE,
            },
        ).single()["c"]
        if not linked:
            raise ValueError(
                f"alias {use.name!r} used by {mention.id} is not in the graph"
            )


def write_co_occurrence(tx, co_occurrence: "CoOccurrence") -> None:
    """One mention, and one other entity its own sentence also names.

    MERGEd on the pair, so a duplicated plan row is invisible in the graph; `_write_tx`
    reports `len(planned)` for a test to compare. No properties: not part of the
    accepted/proposed split, and its mention carries the chapter. A missing endpoint
    raises.
    """
    written = tx.run(
        f"""
        MATCH (m:Mention {{id:$mention_id}}), (e:Entity {{id:$entity_id}})
        MERGE (m)-[r:{CO_OCCURS_WITH}]->(e)
        RETURN count(r) AS c
        """,
        {
            "mention_id": co_occurrence.mention_id,
            "entity_id": co_occurrence.entity_id,
        },
    ).single()["c"]
    if not written:
        raise ValueError(
            f"co-occurrence endpoint missing: {co_occurrence.mention_id} "
            f"-> {co_occurrence.entity_id}"
        )


def _write_edge(tx, edge: WriteEdge) -> None:
    """MERGE the relationship, and refuse an endpoint that is not there.

    A silent MATCH miss would under-write the chapter; raising rolls it back. The type
    is interpolated, but only as a `RelationshipType` value coerced in `plan_write`.
    """
    written = tx.run(
        f"""
        MATCH (a:Entity {{id:$source}}), (b:Entity {{id:$target}})
        MERGE (a)-[r:{edge.rel_type.value}]->(b)
        SET r += $props
        RETURN count(r) AS c
        """,
        {"source": edge.source_id, "target": edge.target_id, "props": edge.properties},
    ).single()["c"]
    if not written:
        raise ValueError(
            f"edge endpoint missing: {edge.source_id} -{edge.rel_type.value}-> {edge.target_id}"
        )


def known_entities(tx, book_prefix: str = "") -> list["EntityNames"]:
    """Every canon entity of this book and every name it answers to.

    Read inside the write transaction, after this chapter's nodes and aliases land, so
    the scan sees this chapter's and earlier chapters' entities. Scoped to the book:
    books share no continuity. Names come only through `ALIAS_OF`; an entity with no
    alias raises. Writing chapter 4 does not re-scan chapter 3 (re-writing is free).
    """

    known: list[EntityNames] = []
    nameless: list[str] = []
    for record in tx.run(
        f"""
        MATCH (e:Entity {{plane:$plane}})
        WHERE $prefix = '' OR e.id STARTS WITH $prefix
        OPTIONAL MATCH (a:{ALIAS_LABEL})-[:{ALIAS_OF}]->(e)
        RETURN e.id AS id, e.name AS name, collect(DISTINCT a.name) AS aliases
        """,
        {"plane": CANON_PLANE, "prefix": book_prefix},
    ):
        aliases = tuple(sorted(n for n in record["aliases"] if n))
        if not aliases:
            nameless.append(record["id"])
            continue
        known.append(EntityNames(id=record["id"], name=record["name"], aliases=aliases))
    if nameless:
        raise ValueError(
            f"{len(nameless)} canon entities carry no :Alias and can never be "
            f"found by name: {', '.join(sorted(nameless)[:5])}"
        )
    return known


def _write_tx(tx, chapter_slug: str, nodes, edges, spine, aliases, replace: bool) -> dict:
    """The whole chapter, in one transaction. Commit or roll back.

    The existing-chapter check and the `--replace` delete run inside, so nothing lands
    between check and write. Order: nodes, aliases (before the scan, which searches
    every alias), spine, edges, mention scan (needs the post-write entity set),
    co-occurrences (planned from those mentions).
    """

    existing = tx.run(
        _CHAPTER_ENTITIES + "RETURN count(n) AS c",
        {"slug": chapter_slug, "plane": CANON_PLANE},
    ).single()["c"]

    deleted_nodes = deleted_edges = 0
    if existing and not replace:
        raise ChapterAlreadyWritten(chapter_slug, existing)
    if replace:
        deleted_nodes, deleted_edges = delete_chapter(tx, chapter_slug)

    for node in nodes:
        _write_node(tx, node)
    write_chapter_aliases(tx, aliases)
    backfill_own_names(tx)
    _write_spine(tx, spine)
    for edge in edges:
        _write_edge(tx, edge)

    # This chapter's book, read off node ids (`mint_id` takes the scheme; section ids
    # may not). Empty means unfiltered: a chapter minting no nodes scans earlier ones.
    book_prefix = f"{nodes[0].id.split(':', 1)[0]}:" if nodes else ""
    entities = known_entities(tx, book_prefix)
    mentions = scan_mentions(spine.sections, entities, chapter_slug)
    for mention in mentions:
        write_mention(tx, mention)

    co_occurrences = plan_co_occurrences(spine.sections, mentions)
    for co_occurrence in co_occurrences:
        write_co_occurrence(tx, co_occurrence)
    names_by_id = {entity.id: entity.name for entity in entities}

    return {
        "nodes": len(nodes),
        "edges": len(edges),
        "aliases": len(aliases),
        "sections": len(spine.sections),
        "describes": len(spine.describes),
        "mentions": len(mentions),
        # The plan's row count, not the graph's: catches a pair MERGE deduplicated.
        "co_occurrences": len(co_occurrences),
        # Computed where the pairs are, so a caller cannot report an unsupported width.
        "co_occurrence_counts": co_occurrence_counts(co_occurrences, names_by_id),
        "widest_sentence": widest_sentence(
            spine.sections, mentions, co_occurrences, names_by_id
        ),
        "scanned_entities": len(entities),
        "alias_uses": sum(len(m.uses) for m in mentions),
        # Computed where the mentions are, so it matches what was written.
        "mention_counts": _mention_census(mentions, entities),
        # Entities this write minted that their own chapter never names; a Counter
        # over mentions cannot show a zero.
        "minted_without_mention": minted_without_mention(nodes, mentions),
        "deleted_nodes": deleted_nodes,
        "deleted_edges": deleted_edges,
    }


def minted_without_mention(nodes: list["WriteNode"], mentions) -> list[str]:
    """Names this write minted that its own chapter's prose never says.

    Not an error or a filter: the DM keeps these, and `mark_unnamed` records the gap.
    This makes the count visible on the write that creates it. A global entity may be
    named elsewhere; the whole-graph invariant settles that.
    """
    named = {m.entity_id for m in mentions}
    return sorted(node.name for node in nodes if node.id not in named)


def _mention_census(mentions, entities: list["EntityNames"]) -> list[tuple[str, int]]:
    """`(name, mentions)` for this chapter, most-mentioned first.

    Printed every write because junk is not filtered out of the scan; it shows up here.
    """

    return mention_counts(mentions, {e.id: e.name for e in entities})


def write_chapter(
    session,
    chapter_slug: str,
    nodes: list[WriteNode],
    edges: list[WriteEdge],
    spine: "ChapterSpine",
    aliases: "list[WriteAlias] | None" = None,
    *,
    replace: bool = False,
) -> dict:
    """Write one chapter's canon, its spine and its aliases in one transaction.

    `execute_write` rolls back on any failure, leaving the chapter as it was. `spine`
    is required: mentions live there, and without them the chapter reads as unwritten.
    `aliases` (hand-authored extras) is optional; every entity gets its own name from
    `backfill_own_names` regardless.
    """
    return session.execute_write(
        _write_tx, chapter_slug, nodes, edges, spine, aliases or [], replace
    )

