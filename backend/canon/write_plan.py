"""Decide what a chapter write contains. Pure: candidates in, nodes, edges and counts out.

Every filter is testable without a database; `writer.write_chapter` runs the result.
"""

from collections.abc import Container, Mapping, Sequence
from dataclasses import replace

from backend.canon.aliases import normalize
from backend.canon.assembler import slugify
from backend.canon.books import LEGACY as LEGACY_BOOK
from backend.canon.books import BookScheme
from backend.canon.constraints import check_edges, exclusive_conflicts
from backend.canon.gazetteer import Gazetteer
from backend.canon.ids import ACCEPTED, PROPOSED, mint_id
from backend.canon.keyed import KeyedIndex, key_reference, keyed_index
from backend.canon.models import CandidateEdge, CandidateNode
from backend.canon.sections import LEGACY_SCHEME, KeyScheme
from backend.canon.write_types import (
    LOCATION_LABEL,
    FilterReport,
    WriteEdge,
    WriteNode,
)
from backend.graph.schema import (
    RELATIONSHIP_DOMAIN_RANGE,
    EntityType,
    LocationSubtype,
    RelationshipType,
)


def _fold(name: str) -> str:
    """Case-insensitive on the stripped string, as `constraints._fold` folds.

    Strict on purpose: loose matching let a regex shotgun outscore a real extractor.
    """
    return name.strip().casefold()


def _entity_type(raw: str) -> EntityType | None:
    """The ontology's type for a candidate's `entity_type`, or None if unknown."""
    try:
        return EntityType(raw.strip())
    except ValueError:
        return None


def _endpoint_ids(
    name: str,
    section_index: int,
    keyed: KeyedIndex,
    ids_by_name: dict[str, set[str]],
    ids_by_section: dict[int, set[str]],
) -> set[str]:
    """The nodes an edge's endpoint name could mean, narrowed by its section.

    An edge from `K61a. Empty Cell` means that cell, not K62a's; otherwise the
    folded-name index decides.
    """
    if keyed.keys_own_name(name, section_index):
        scoped = ids_by_section.get(section_index)
        if scoped:
            return scoped
    return ids_by_name.get(_fold(name), set())


def _as_write_node(
    node: CandidateNode, node_id: str, chapter_slug: str, name: str = ""
) -> WriteNode:
    """A candidate with its id minted and the caller's chapter slug stamped.

    Description and section provenance stay in the run artifact (see
    `WriteNode.properties`). `name` overrides the candidate's own for key references.
    """
    return WriteNode(
        id=node_id,
        name=name or node.name,
        entity_types=(node.entity_type,),
        chapter_slug=chapter_slug,
        votes=node.votes,
    )


def resolve_endpoint(
    ids: set[str],
    by_id: dict[str, WriteNode],
    allowed: frozenset[EntityType] | None,
) -> tuple[str | None, bool]:
    """Which node an edge's endpoint name means. `(id, was_resolved)`.

    One id is the ordinary case. Several (a name keyed twice, or keyed and unkeyed)
    resolve only when exactly one has a type the relationship's domain/range admits;
    otherwise the caller drops the edge rather than invent an assertion. Any admitted
    type counts; a type outside the ontology never does.
    """
    if len(ids) == 1:
        return next(iter(ids)), False
    if allowed is None:
        return None, False
    satisfying = [
        i for i in ids if any(_entity_type(t) in allowed for t in by_id[i].entity_types)
    ]
    if len(satisfying) == 1:
        return satisfying[0], True
    return None, False



def _subtype_of(
    node: WriteNode,
    keyed: KeyedIndex,
    key_by_id: dict[str, str],
    chapter_place_ids: set[str],
    subtypes: Mapping[str, LocationSubtype],
) -> str:
    """Where a place sits in the hierarchy. `""` when nothing decides it.

    Priority: the hand-authored seed (a human beats a key convention), then the key
    (suffixed = room, else building), then SITE for the chapter's own place. No default
    rung: a guess must not look like a derivation. Only LOCATION nodes get one.
    """
    if LOCATION_LABEL not in node.labels:
        return ""
    authored = subtypes.get(slugify(node.name))
    if authored is not None:
        return authored.value
    key = key_by_id.get(node.id)
    if key:
        return keyed.subtype_for_key(key).value
    if node.id in chapter_place_ids:
        return LocationSubtype.SITE.value
    return ""


def _mark_conflicts(edges: list[WriteEdge], report: FilterReport) -> list[WriteEdge]:
    """Record every mutual-exclusion conflict on both edges. Drop neither.

    Runs over minted ids, not names. The one winner rule: ACCEPTED beats PROPOSED and
    the loser is marked `conflicted` but still written. Two PROPOSED edges both stay
    (nothing can rank them); two ACCEPTED in conflict is a deriver defect, reported.
    """
    conflicts = exclusive_conflicts([(e.source_id, e.target_id, e.rel_type) for e in edges])
    if not conflicts:
        return edges

    demoted: set[int] = set()
    contradicts: dict[int, list[str]] = {}
    for left, right in conflicts:
        report.conflicts.append(
            f"{edges[left].source_id} -{edges[left].rel_type.value}|"
            f"{edges[right].rel_type.value}-> {edges[left].target_id}"
            f"  ({edges[left].status} vs {edges[right].status})"
        )
        contradicts.setdefault(left, []).append(edges[right].rel_type.value)
        contradicts.setdefault(right, []).append(edges[left].rel_type.value)
        left_accepted = edges[left].status == ACCEPTED
        right_accepted = edges[right].status == ACCEPTED
        if left_accepted and not right_accepted:
            demoted.add(right)
        elif right_accepted and not left_accepted:
            demoted.add(left)
    report.exclusive_conflicts = len(conflicts)
    report.conflicted_edges = len(demoted)

    return [
        replace(
            edge,
            conflict=",".join(sorted(set(contradicts[index]))),
            conflicted=index in demoted,
        )
        if index in contradicts
        else edge
        for index, edge in enumerate(edges)
    ]


def _mark_node_status(
    nodes: list[WriteNode], edges: list[WriteEdge], keyed_ids: set[str]
) -> list[WriteNode]:
    """A node is ACCEPTED when the book keys it, or an accepted edge attaches.

    A keyed heading is the book's own assertion, even with no edges. A `conflicted`
    edge confers nothing.
    """
    accepted_ids = set(keyed_ids)
    for edge in edges:
        if edge.status == ACCEPTED:
            accepted_ids.update({edge.source_id, edge.target_id})
    return [
        replace(node, status=ACCEPTED if node.id in accepted_ids else PROPOSED)
        for node in nodes
    ]


def plan_write(
    nodes: list[CandidateNode],
    edges: list[CandidateEdge],
    gazetteer: Gazetteer | None,
    chapter_slug: str,
    *,
    chapter_place: str | None = None,
    subtypes: Mapping[str, LocationSubtype] | None = None,
    artifacts: Container[str] | None = None,
    keyed_headings: Sequence[tuple[str, str]] = (),
    book_names: Container[str] = frozenset(),
    cross_references: Container[str] = frozenset(),
    scheme: KeyScheme = LEGACY_SCHEME,
    #: Which book, and how far an unkeyed name reaches; `scheme` is how areas are numbered.
    book: BookScheme = LEGACY_BOOK,
) -> tuple[list[WriteNode], list[WriteEdge], FilterReport]:
    """Decide exactly what to write, and count every candidate that is dropped.

    `chapter_slug` is the caller's (the loop keys on the corpus filename).
    `chapter_place` is minted as an ACCEPTED node so `derive_structure`'s top-level
    CONTAINS edges land. Authored `subtypes` win over derived rungs; `artifacts` is
    wholly authored.

    Filters, in order: self-loops; type-impossible edges (judged against every
    candidate node, before any drop); junk names (book-named candidates exempt);
    dangling or ambiguous edges, unless domain/range resolves one (stamped
    `endpoint_resolved`). Then, filtering nothing, nodes and edges are stamped
    accepted/proposed and conflicts recorded.

    Raises ValueError on an unknown relationship type: rel types are interpolated into
    Cypher.
    """
    report = FilterReport(candidate_nodes=len(nodes), candidate_edges=len(edges))

    # 1 -- self-loops
    surviving_edges: list[CandidateEdge] = []
    for edge in edges:
        if _fold(edge.source_name) == _fold(edge.target_name):
            report.self_loops += 1
            report.dropped_self_loops.append(f"{edge.source_name} -{edge.rel_type}->")
            continue
        surviving_edges.append(edge)

    # 2 -- type-impossible edges, judged against every candidate node's type
    violating = {v.edge_index for v in check_edges(nodes, surviving_edges)}
    for index in sorted(violating):
        bad = surviving_edges[index]
        report.dropped_violations.append(
            f"{bad.source_name} -{bad.rel_type}-> {bad.target_name}"
        )
    report.constraint_violations = len(violating)
    surviving_edges = [e for i, e in enumerate(surviving_edges) if i not in violating]

    # 3 -- junk. The book asserts (keyed places, `book_names`); the gazetteer only
    # supplements.
    keyed = keyed_index(nodes, scheme)
    kept_nodes: list[CandidateNode] = []
    for node in nodes:
        if slugify(node.name) in keyed.place_slugs or normalize(node.name) in book_names:
            report.book_asserted += 1
            kept_nodes.append(node)
            continue
        if gazetteer is not None:
            if gazetteer.is_known(node.name):
                kept_nodes.append(node)
                continue
            report.gazetteer_dropped += 1
            report.dropped_gazetteer.append(f"{node.entity_type} {node.name}")
            continue
        # No gazetteer for this book, so shape decides: a name with no capital letter
        # is a common noun. Noisier, but `retrieval.anchorable_forms` keeps junk inert.
        if any(word[:1].isupper() for word in node.name.split()):
            kept_nodes.append(node)
            continue
        report.shape_dropped += 1
        report.dropped_shape.append(f"{node.entity_type} {node.name}")

    # Ids, and the indexes the edges resolve through.
    by_id: dict[str, WriteNode] = {}
    ids_by_name: dict[str, set[str]] = {}
    ids_by_section: dict[int, set[str]] = {}
    provenance_rank: dict[str, int] = {}
    #: id -> every type any candidate gave it; all are kept as labels.
    types_seen: dict[str, list[str]] = {}
    # Ids the book itself asserts (keyed heading or chapter title): accepted with no edge.
    keyed_ids: set[str] = set()
    #: id -> the key that minted it, so the rung reads off the same key.
    key_by_id: dict[str, str] = {}
    for node in kept_nodes:
        # A key reference (`area V7`, `V7`) is that keyed area, named by its heading.
        # A cross-reference stub (an area pointing at another chapter) stays unkeyed,
        # so it falls through to the existing global id rather than duplicating it.
        pointed_at = key_reference(node.name, keyed_headings)
        if pointed_at:
            node_name = next(
                name for key, name in keyed_headings if key == pointed_at
            )
            node_key, undecidable = pointed_at, False
        elif node.name in cross_references:
            node_name, node_key, undecidable = node.name, "", False
        else:
            node_name = node.name
            node_key, undecidable = keyed.key_for(node.name, node.section_index)
        if undecidable:
            # A name two sections key, mentioned from neither: choosing would invent a room.
            report.undecidable_keyed += 1
            report.dropped_undecidable_keyed.append(
                f"{node.entity_type} {node.name} "
                f"({'/'.join(keyed.keys_by_place[slugify(node.name)])})"
            )
            continue
        if not slugify(node.name) and not node_key:
            # A name that slugifies to nothing cannot be given an id at all.
            report.unnameable += 1
            continue
        node_id = mint_id(chapter_slug, node_name, node_key, scheme=book)
        if node_key:
            keyed_ids.add(node_id)
            key_by_id[node_id] = node_key
        # Indexed under every spelling, duplicate or not, so any spelling leads an edge
        # to the node and section-derived edges reach the room that section keys.
        ids_by_name.setdefault(_fold(node.name), set()).add(node_id)
        # Also under the book's spelling, so `area V1` and `Grand Entrance` both resolve.
        if node_name != node.name:
            ids_by_name.setdefault(_fold(node_name), set()).add(node_id)
        if keyed.keys_own_name(node.name, node.section_index):
            ids_by_section.setdefault(node.section_index, set()).add(node_id)

        # Name tiebreak, highest rank wins, earliest wins a tie:
        #   2  the section that keys this room, spelling it as the book does
        #   1  the section that keys this room
        #   0  anything else
        # The name matters: the mention scan searches every section for it.
        rank = 0
        if pointed_at:
            # `node_name` is the book's own heading, so it wins outright.
            rank = 2
        elif keyed.keys_own_name(node.name, node.section_index):
            rank = 2 if keyed.spells_it_as_the_book_does(node.name, node.section_index) else 1
        # Types union across every candidate for this id; the tiebreak picks a name only.
        types_seen.setdefault(node_id, []).append(node.entity_type)
        if node_id in by_id:
            report.duplicate_nodes += 1
            if rank > provenance_rank[node_id]:
                by_id[node_id] = _as_write_node(node, node_id, chapter_slug, node_name)
                provenance_rank[node_id] = rank
            continue
        by_id[node_id] = _as_write_node(node, node_id, chapter_slug, node_name)
        provenance_rank[node_id] = rank

    # The chapter's own place, source of `derive_structure`'s top-level CONTAINS edges.
    # Only when the chapter keys an area: a title alone is not evidence of a place.
    if chapter_place and keyed.place_slugs:
        place_id = mint_id(chapter_slug, chapter_place, scheme=book)
        keyed_ids.add(place_id)
        # No key, so no rung from `key_by_id`; `_subtype_of` gives it SITE unless authored.
        chapter_place_ids = {place_id}
        types_seen.setdefault(place_id, []).append(LOCATION_LABEL)
        ids_by_name.setdefault(_fold(chapter_place), set()).add(place_id)
        # Don't overwrite a candidate's node: it carries a real section heading.
        if place_id not in by_id:
            by_id[place_id] = WriteNode(
                id=place_id,
                name=chapter_place,
                entity_types=(LOCATION_LABEL,),
                chapter_slug=chapter_slug,
            )
            provenance_rank[place_id] = 0
            report.derived_nodes += 1
    else:
        chapter_place_ids = set()

    # Every keyed room the book heads, whether or not extraction noticed it: a keyed
    # heading is the book naming a place. An existing candidate node is kept.
    for key, place_name in keyed_headings:
        room_id = mint_id(chapter_slug, place_name, key, scheme=book)
        types_seen.setdefault(room_id, []).append(LOCATION_LABEL)
        ids_by_name.setdefault(_fold(place_name), set()).add(room_id)
        if room_id not in by_id:
            by_id[room_id] = WriteNode(
                id=room_id,
                name=place_name,
                entity_types=(LOCATION_LABEL,),
                chapter_slug=chapter_slug,
            )
            provenance_rank[room_id] = 0
            report.derived_nodes += 1

    # Two passes: `_subtype_of` and `artifact_label` read `labels`, so types are
    # unioned first.
    subtypes = subtypes or {}
    artifacts = artifacts if artifacts is not None else frozenset()
    by_id = {
        node_id: replace(written, entity_types=tuple(sorted(set(types_seen[node_id]))))
        for node_id, written in by_id.items()
    }
    by_id = {
        node_id: replace(
            written,
            location_subtype=_subtype_of(
                written, keyed, key_by_id, chapter_place_ids, subtypes
            ),
            # Whole-name slug, never substring (`Holy Symbol` is not `... of Ravenkind`).
            is_artifact=slugify(written.name) in artifacts,
        )
        for node_id, written in by_id.items()
    }

    report.ambiguous_names = sorted(name for name, ids in ids_by_name.items() if len(ids) > 1)

    # 4 -- edges whose endpoints did not survive, or which name an entity that
    # two surviving nodes both answer to.
    write_edges: list[WriteEdge] = []
    seen: set[tuple[str, str, str]] = set()
    for edge in surviving_edges:
        # Coerced first: this stands between a corrupt artifact and interpolated Cypher.
        rel = RelationshipType(edge.rel_type.strip())
        source_ids = _endpoint_ids(edge.source_name, edge.section_index, keyed, ids_by_name,
                                   ids_by_section)
        target_ids = _endpoint_ids(edge.target_name, edge.section_index, keyed, ids_by_name,
                                   ids_by_section)
        label = f"{edge.source_name} -{edge.rel_type}-> {edge.target_name}"
        if not source_ids or not target_ids:
            report.dangling_edges += 1
            report.dropped_dangling.append(label)
            continue
        # A disputed name is settled only by the domain/range table; otherwise drop it.
        domain, range_ = RELATIONSHIP_DOMAIN_RANGE.get(rel, (None, None))
        source_id, source_resolved = resolve_endpoint(source_ids, by_id, domain)
        target_id, target_resolved = resolve_endpoint(target_ids, by_id, range_)
        if source_id is None or target_id is None:
            report.ambiguous_edges += 1
            report.dropped_ambiguous.append(label)
            continue
        key = (source_id, rel.value, target_id)
        if key in seen:
            report.duplicate_edges += 1
            continue
        seen.add(key)
        # Counted after the duplicate check so `resolved_endpoints` has no phantoms.
        resolved = "constraint" if (source_resolved or target_resolved) else ""
        if resolved:
            report.endpoint_resolved += 1
            report.resolved_endpoints.append(
                f"{label}  ->  {source_id if source_resolved else target_id}"
            )
        write_edges.append(
            WriteEdge(
                source_id=source_id,
                target_id=target_id,
                rel_type=rel,
                chapter_slug=chapter_slug,
                evidence=edge.evidence,
                section_heading=edge.section_heading,
                section_index=edge.section_index,
                votes=edge.votes,
                endpoint_resolved=resolved,
            )
        )

    # 5 -- contradictions and the trust split; neither drops anything.
    write_edges = _mark_conflicts(write_edges, report)
    write_nodes = _mark_node_status(list(by_id.values()), write_edges, keyed_ids)

    report.accepted_edges = sum(1 for e in write_edges if e.status == ACCEPTED)
    report.proposed_edges = len(write_edges) - report.accepted_edges
    report.accepted_nodes = sum(1 for n in write_nodes if n.status == ACCEPTED)
    report.proposed_nodes = len(write_nodes) - report.accepted_nodes
    report.written_nodes = len(write_nodes)
    report.written_edges = len(write_edges)
    return write_nodes, write_edges, report
