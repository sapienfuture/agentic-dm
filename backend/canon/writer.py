"""Write one chapter's canon candidates into Neo4j, atomically.

`plan_write` is pure (candidates in, nodes/edges and drop counts out), so every filter
is testable without a database. `write_chapter` runs the plan in ONE transaction: the
loop treats any chapter with a node as done, so a half-committed chapter would stay
truncated forever.

Canon plane only. Campaign play layered on these nodes is never deleted here, which is
why `--replace` refuses rather than reaching for DETACH DELETE.
"""

import logging
import re
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from neo4j.exceptions import Neo4jError

from backend.canon.assembler import slugify
from backend.canon.books import LEGACY as LEGACY_BOOK
from backend.canon.books import BookScheme
from backend.canon.constraints import check_edges, exclusive_conflicts
from backend.canon.gazetteer import Gazetteer
from backend.canon.models import CandidateEdge, CandidateNode
from backend.canon.sections import LEGACY_SCHEME, KeyScheme
from backend.canon.structure import STRUCTURAL_EVIDENCE
from backend.graph.schema import (
    ALIAS_LABEL,
    ALIAS_OF,
    ARTIFACT_LABEL,
    CANON_ENTITY_TYPES,
    CO_OCCURS_WITH,
    DESCRIBES,
    GRAPH_SCHEMA,
    HAS_CHAPTER,
    HAS_SECTION,
    IN_SECTION,
    LAYER_MAP,
    REFERS_TO,
    RELATIONSHIP_DOMAIN_RANGE,
    USES_ALIAS,
    EntityType,
    LocationSubtype,
    RelationshipType,
)

if TYPE_CHECKING:  # `spine` imports `mint_id` and `BOOK` from here: no runtime cycle.
    from backend.canon.aliases import WriteAlias
    from backend.canon.cooccurrence import CoOccurrence
    from backend.canon.spine import ChapterSpine, EntityNames, WriteMention

#: The book's own canon, shared by every campaign. The resolver filters on this
#: property; an unstamped node is invisible to it.
CANON_PLANE = "canon"

#: Derived from the document's structure: deterministic, safe to read as settled.
ACCEPTED = "accepted"

#: Everything the LLM proposed: queryable but never settled canon (a hand read
#: found about a third wrong).
PROPOSED = "proposed"

#: A proposed edge contradicting an ACCEPTED one between the same endpoints. The only
#: case where a winner is picked; two contradicting PROPOSED edges both stay proposed.
CONFLICTED = "conflicted"

#: Legacy book prefix, kept for importers. `books.BookScheme` carries the prefix and
#: the scoping rule: entities merge across one book's chapters, never across books.
BOOK = LEGACY_BOOK.prefix

#: Labels a canon node may carry beside `:Entity`. Labels are interpolated into
#: Cypher, so this allowlist is what stops a corrupt `entity_type` injecting Cypher.
CANON_LABELS: frozenset[str] = frozenset(t.value for t in CANON_ENTITY_TYPES)

#: LOCATION hierarchy rungs; the same Cypher-injection allowlist as `CANON_LABELS`.
LOCATION_SUBTYPE_LABELS: frozenset[str] = frozenset(s.value for s in LocationSubtype)

#: A rung applies only to nodes carrying this label (an ITEM gets none).
LOCATION_LABEL = EntityType.LOCATION.value

#: `:Artifact` applies only to nodes carrying this label.
ITEM_LABEL = EntityType.ITEM.value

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


def mint_id(
    chapter_slug: str, name: str, key: str = "", *, scheme: BookScheme = LEGACY_BOOK
) -> str:
    """`cos:<name-slug>`, or `cos:<chapter-slug>:<key>-<name-slug>` when keyed.

    Unkeyed entities are global to the book (one Madam Eva, not one per chapter); two
    people sharing a name would collapse, an accepted trade. A keyed place resolves to
    `(book, chapter, key)`, never its name: a chapter can key several distinct `Empty
    Cell`s. The type is not in the id, so a disputed type adds labels to one node.
    """
    tail = "-".join(part for part in (key.strip().lower(), slugify(name)) if part)
    if key.strip():
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    # Anthologies scope unkeyed names to the chapter too (thirteen heists, thirteen
    # vaults). The keyed-shaped result is correctly read by `duplicates.is_keyed` as
    # never-merge.
    if scheme.scopes_to_chapter(name):
        return f"{scheme.prefix}:{chapter_slug}:{tail}"
    return f"{scheme.prefix}:{tail}"


@dataclass(frozen=True)
class WriteNode:
    """One canon entity, with its id already minted."""

    id: str
    name: str
    #: Every type any candidate gave this id, sorted; disagreeing samples all become labels.
    entity_types: tuple[str, ...]
    #: The chapter being written: bookkeeping, not a property of a global entity.
    chapter_slug: str
    votes: int = 0
    #: ACCEPTED when the book keys it or an accepted edge attaches. Defaults to
    #: PROPOSED: acceptance must be earned from evidence.
    status: str = PROPOSED
    #: A `LocationSubtype` value, or `""` when unclassified (never defaulted). A scalar:
    #: rungs are one ladder, so two at once is a contradiction.
    location_subtype: str = ""
    #: Whether the authored seed names this item an artifact; never defaulted true.
    is_artifact: bool = False

    @property
    def labels(self) -> tuple[str, ...]:
        """The Neo4j labels beside `:Entity`, one per type, sorted.

        Filtered through `CANON_LABELS` because labels are interpolated into Cypher; a
        non-canon type confers no label, leaving a plain `:Entity`.
        """
        return tuple(sorted(t for t in self.entity_types if t in CANON_LABELS))

    @property
    def subtype_label(self) -> str:
        """The hierarchy rung's label, or `""` when there is none to write.

        Separate from `labels` because a type label is only ever added, while a rung
        replaces the previous rung. Allowlisted (interpolated into Cypher) and gated on
        the node being a LOCATION.
        """
        if LOCATION_LABEL not in self.labels:
            return ""
        return self.location_subtype if self.location_subtype in LOCATION_SUBTYPE_LABELS else ""

    @property
    def artifact_label(self) -> str:
        """`:Artifact`, or `""` for plain items. Gated on the node being an ITEM.

        Added and never replaced (it has no sibling). Needs no allowlist: the label text
        is this module's constant; the seed only selects which node.
        """
        return ARTIFACT_LABEL if self.is_artifact and ITEM_LABEL in self.labels else ""

    @property
    def properties(self) -> dict:
        """What lands on the node. `id` is the MERGE key, so it is not here.

        No `entity_type` (the labels are the type), no chapter or section fields (each
        appearance is a `:Mention`), and no `description` (single-valued and
        last-write-wins; the book's words live on mentions). `display_name` duplicates
        `name` so Neo4j Browser can caption every node kind with one rule.
        """
        return {
            "name": self.name,
            "display_name": self.name,
            "plane": CANON_PLANE,
            "votes": self.votes,
            "status": self.status,
        }


@dataclass(frozen=True)
class WriteEdge:
    """One canon relationship, endpoints already resolved to ids."""

    source_id: str
    target_id: str
    rel_type: RelationshipType
    chapter_slug: str
    evidence: str = ""
    section_heading: str = ""
    section_index: int = -1
    votes: int = 0
    #: `"constraint"` when `_resolve_endpoint` picked an endpoint out of a disputed name.
    endpoint_resolved: str = ""
    #: Relationship types this edge contradicts between these endpoints, comma-joined.
    conflict: str = ""
    #: Set only on a PROPOSED edge that lost to an ACCEPTED one (see `CONFLICTED`).
    conflicted: bool = False

    @property
    def status(self) -> str:
        """`accepted` | `proposed` | `conflicted`.

        Derived from `evidence` rather than stored, so it cannot drift; structural
        evidence is the only signal separating the deterministic layer from LLM output.
        """
        if self.conflicted:
            return CONFLICTED
        return ACCEPTED if self.evidence.strip() == STRUCTURAL_EVIDENCE else PROPOSED

    @property
    def properties(self) -> dict:
        """What lands on the relationship.

        `layer` derives from LAYER_MAP (absent for a None mapping). `evidence` and
        `status` let readers tell the structural layer from LLM output.
        `endpoint_resolved` flags edges whose endpoint was chosen to satisfy domain/range,
        where the verifier's constraint check is vacuous by construction.
        """
        props: dict = {
            "plane": CANON_PLANE,
            "chapter_slug": self.chapter_slug,
            "evidence": self.evidence,
            "section_heading": self.section_heading,
            "section_index": self.section_index,
            "votes": self.votes,
            "status": self.status,
        }
        layer = LAYER_MAP[self.rel_type]
        if layer is not None:
            props["layer"] = layer.value
        # Absent rather than "": an unresolved edge must not look resolved.
        if self.endpoint_resolved:
            props["endpoint_resolved"] = self.endpoint_resolved
        # Absent unless real, so the few conflicts a G3 reviewer filters for stand out.
        if self.conflict:
            props["conflict"] = self.conflict
        return props


@dataclass
class FilterReport:
    """Why every candidate that did not reach the graph did not reach it.

    Every drop is counted and printed: silent filtering has hidden defects before.
    """

    candidate_nodes: int = 0
    candidate_edges: int = 0
    # Not a drop: nodes this stage minted. Identity: written + drops == candidates + derived.
    derived_nodes: int = 0
    # Node drops
    gazetteer_dropped: int = 0
    #: Dropped by name shape, the filter for a book with no gazetteer.
    shape_dropped: int = 0
    # Not a drop: kept because the BOOK names them (keyed area or surviving heading).
    book_asserted: int = 0
    unnameable: int = 0
    undecidable_keyed: int = 0
    duplicate_nodes: int = 0
    # Edge drops, in the order they are applied
    self_loops: int = 0
    constraint_violations: int = 0
    dangling_edges: int = 0
    ambiguous_edges: int = 0
    duplicate_edges: int = 0
    # Not a drop: domain/range picked an endpoint, so the constraint check is vacuous.
    endpoint_resolved: int = 0
    # Not drops: both halves of a conflict are written. `exclusive_conflicts` counts
    # pairs, `conflicted_edges` demoted edges; never sum them.
    exclusive_conflicts: int = 0
    conflicted_edges: int = 0
    # The accepted/proposed split. `proposed_*` includes conflicted edges, so
    # accepted + proposed == written.
    accepted_nodes: int = 0
    proposed_nodes: int = 0
    accepted_edges: int = 0
    proposed_edges: int = 0
    written_nodes: int = 0
    written_edges: int = 0
    # Samples, so a reader can see WHAT was dropped and not only how much.
    dropped_gazetteer: list[str] = field(default_factory=list)
    dropped_shape: list[str] = field(default_factory=list)
    dropped_undecidable_keyed: list[str] = field(default_factory=list)
    dropped_self_loops: list[str] = field(default_factory=list)
    dropped_violations: list[str] = field(default_factory=list)
    dropped_dangling: list[str] = field(default_factory=list)
    dropped_ambiguous: list[str] = field(default_factory=list)
    resolved_endpoints: list[str] = field(default_factory=list)
    ambiguous_names: list[str] = field(default_factory=list)
    #: One line per conflicting pair, uncapped: the record a human reads at gate G3.
    conflicts: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        """The counts alone, for the run artifact."""
        return {
            "candidate_nodes": self.candidate_nodes,
            "candidate_edges": self.candidate_edges,
            "derived_nodes": self.derived_nodes,
            "gazetteer_dropped": self.gazetteer_dropped,
            "shape_dropped": self.shape_dropped,
            "book_asserted": self.book_asserted,
            "unnameable": self.unnameable,
            "undecidable_keyed": self.undecidable_keyed,
            "duplicate_nodes": self.duplicate_nodes,
            "self_loops": self.self_loops,
            "constraint_violations": self.constraint_violations,
            "dangling_edges": self.dangling_edges,
            "ambiguous_edges": self.ambiguous_edges,
            "duplicate_edges": self.duplicate_edges,
            "endpoint_resolved": self.endpoint_resolved,
            "exclusive_conflicts": self.exclusive_conflicts,
            "conflicted_edges": self.conflicted_edges,
            "accepted_nodes": self.accepted_nodes,
            "proposed_nodes": self.proposed_nodes,
            "accepted_edges": self.accepted_edges,
            "proposed_edges": self.proposed_edges,
            "written_nodes": self.written_nodes,
            "written_edges": self.written_edges,
        }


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


@dataclass(frozen=True)
class KeyedIndex:
    """Every keyed area this chapter's sections name, by section and by name.

    Read off section headings via the shared `KEYED_HEADING`; prose headings key
    nothing. Places match on slug, not text, so names that mint the same id (curly vs
    straight apostrophe) are one place here too.
    """

    #: section_index -> (key, place slug, place as the heading writes it)
    by_section: dict[int, tuple[str, str, str]]
    #: place slug -> the distinct keys naming it, in first-seen order
    keys_by_place: dict[str, list[str]]
    #: Keys with a sub-area suffix (`e5g`, not `e5`), from the match that built the key.
    subarea_keys: frozenset[str] = frozenset()

    @property
    def place_slugs(self) -> set[str]:
        """Slugs of every keyed place -- the gazetteer's exempt set."""
        return set(self.keys_by_place)

    def subtype_for_key(self, key: str) -> LocationSubtype:
        """The hierarchy rung a key implies. `E5g` is a room, `E5` a building."""
        return LocationSubtype.AREA if key in self.subarea_keys else LocationSubtype.SITE

    def keys_own_name(self, name: str, section_index: int) -> bool:
        """Whether this section's own heading keys this very name."""
        entry = self.by_section.get(section_index)
        return entry is not None and entry[1] == slugify(name)

    def spells_it_as_the_book_does(self, name: str, section_index: int) -> bool:
        """Whether this candidate spells the place exactly as its own heading does."""
        entry = self.by_section.get(section_index)
        return entry is not None and entry[2] == name.strip()

    def key_for(self, name: str, section_index: int) -> tuple[str, bool]:
        """`(key, undecidable)` for a candidate. `("", False)` means not keyed.

        The candidate's own section decides first; else a name keyed exactly once is
        that room anywhere. A name keyed by two sections, mentioned from neither, is
        undecidable: picking would invent a room, so the caller drops it.
        """
        keys = self.keys_by_place.get(slugify(name))
        if not keys:
            return "", False
        if self.keys_own_name(name, section_index):
            return self.by_section[section_index][0], False
        if len(keys) == 1:
            return keys[0], False
        return "", True


#: A candidate that merely points at a keyed area (`area V7`, bare `V7`) rather than
#: being one. Vocabulary matches `sections._AREA_REFERENCE`.
_KEY_REFERENCE = re.compile(r"^(?:areas?|rooms?)\s+(?P<key>\S{1,4})$", re.IGNORECASE)


def key_reference(name: str, keyed_headings: "Sequence[tuple[str, str]]") -> str:
    """The key a candidate points at, or `""` if it names something itself.

    Resolves `area V7` and a bare `V7` only against keys this chapter heads; never
    invents one.
    """
    stripped = name.strip()
    match = _KEY_REFERENCE.match(stripped)
    candidate = (match.group("key") if match else stripped).casefold()
    for key, _ in keyed_headings:
        if key.casefold() == candidate:
            return key
    return ""


def keyed_index(
    nodes: list[CandidateNode], scheme: KeyScheme = LEGACY_SCHEME
) -> KeyedIndex:
    """Build the chapter's keyed-area index from its candidates' provenance."""
    by_section: dict[int, tuple[str, str, str]] = {}
    keys_by_place: dict[str, list[str]] = {}
    subarea_keys: set[str] = set()
    for node in nodes:
        match = scheme.match(node.section_heading)
        if not match:
            continue
        suffix = match.suffix
        key = match.key
        if suffix:
            subarea_keys.add(key)
        place = match.name
        by_section.setdefault(node.section_index, (key, slugify(place), place))
        keys = keys_by_place.setdefault(slugify(place), [])
        if key not in keys:
            keys.append(key)
    return KeyedIndex(
        by_section=by_section,
        keys_by_place=keys_by_place,
        subarea_keys=frozenset(subarea_keys),
    )


def keyed_place_slugs(nodes: list[CandidateNode]) -> set[str]:
    """The slugs of every keyed area this chapter's sections name."""
    return keyed_index(nodes).place_slugs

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


def _resolve_endpoint(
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


def restrict_to_accepted(
    nodes: list[WriteNode], edges: list[WriteEdge]
) -> tuple[list[WriteNode], list[WriteEdge]]:
    """The `--accepted-only` view: derived edges, and the nodes they need.

    Isolated nodes are dropped, else the loop's predicate would count them as canon.
    Pure and separate from `plan_write` so the default path is unaffected.
    """
    kept_edges = [edge for edge in edges if edge.status == ACCEPTED]
    needed = {edge.source_id for edge in kept_edges} | {edge.target_id for edge in kept_edges}
    return [node for node in nodes if node.id in needed], kept_edges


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
    # supplements. Imported here: `aliases` -> `spine` -> this module is a cycle.
    from backend.canon.aliases import normalize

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
        source_id, source_resolved = _resolve_endpoint(source_ids, by_id, domain)
        target_id, target_resolved = _resolve_endpoint(target_ids, by_id, range_)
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


def _delete_chapter(tx, chapter_slug: str) -> tuple[int, int]:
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
    doomed = _CHAPTER_ENTITIES + f"""
    WITH n, [s IN ({_CHAPTERS_OF_NODE}) WHERE s <> $slug] AS others
    WHERE size(others) = 0
    """
    attached = tx.run(
        doomed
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

    # The node set is read BEFORE any delete: deleting this chapter's mentions
    # removes half of what identifies the nodes it owns.
    ids = tx.run(doomed + "RETURN collect(n.id) AS ids", scope).single()["ids"]

    # Counted, because it is compared against what the plan wrote.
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
    tx.run(
        "MATCH (m:Mention {plane:$plane, chapter_slug:$slug}) DETACH DELETE m",
        scope,
    )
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
    # Before the nodes, since `DELETE n` is not DETACH. Alias names are collected first
    # so the orphan sweep below can only reach aliases this delete touched.
    orphan_candidates = tx.run(
        f"""
        MATCH (n:Entity {{plane:$plane}})<-[r:{ALIAS_OF}]-(a:{ALIAS_LABEL})
        WHERE n.id IN $ids
        DELETE r
        RETURN collect(DISTINCT a.name) AS names
        """,
        {"ids": ids, "plane": CANON_PLANE},
    ).single()["names"]
    nodes = tx.run(
        """
        MATCH (n:Entity {plane:$plane}) WHERE n.id IN $ids
        DELETE n
        RETURN count(n) AS c
        """,
        {"ids": ids, "plane": CANON_PLANE},
    ).single()["c"]
    # Within that set, delete aliases nothing answers to (an `:Alias` is global).
    tx.run(
        f"""
        MATCH (a:{ALIAS_LABEL})
        WHERE a.name IN $names AND NOT (a)-[:{ALIAS_OF}]->()
        DETACH DELETE a
        """,
        {"names": orphan_candidates},
    )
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


def _write_alias(tx, alias: "WriteAlias") -> None:
    """One surface form, and the `ALIAS_OF` edge to the entity it names.

    `:Alias` is MERGEd on `name` alone, so it is global and a shared name visibly
    points at several entities. A missing entity raises: a silent MATCH miss would
    leave an entity unreachable by name. `ALIAS_OF` carries no `chapter_slug`: no
    chapter owns what a thing is called.
    """
    written = tx.run(
        f"""
        MATCH (e:Entity {{id:$entity_id}})
        MERGE (a:{ALIAS_LABEL} {{name:$name}})
        SET a += $props
        MERGE (a)-[r:{ALIAS_OF}]->(e)
        SET r.plane = $plane
        RETURN count(a) AS c
        """,
        {
            "entity_id": alias.entity_id,
            "name": alias.name,
            "props": alias.properties,
            "plane": CANON_PLANE,
        },
    ).single()["c"]
    if not written:
        raise ValueError(f"alias endpoint missing: {alias.name!r} of {alias.entity_id}")


#: Give every canon entity in the plane its own name as an `:Alias`. Not chapter-scoped
#: on purpose: it asserts nothing a chapter could dispute and makes alias resolution
#: total, `load_seed` nodes included. Runs after `_delete_chapter`.
_BACKFILL_ALIASES = f"""
MATCH (e:Entity {{plane:$plane}})
WHERE e.name IS NOT NULL AND trim(e.name) <> ''
MERGE (a:{ALIAS_LABEL} {{name:e.name}})
SET a.normalized = toLower(trim(replace(e.name, '’', "'"))),
    a.display_name = e.name
MERGE (a)-[r:{ALIAS_OF}]->(e)
SET r.plane = $plane
RETURN count(a) AS c
"""


def _write_mention(tx, mention: "WriteMention") -> None:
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


def _write_co_occurrence(tx, co_occurrence: "CoOccurrence") -> None:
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


def _known_entities(tx, book_prefix: str = "") -> list["EntityNames"]:
    """Every canon entity of this book and every name it answers to.

    Read inside the write transaction, after this chapter's nodes and aliases land, so
    the scan sees this chapter's and earlier chapters' entities. Scoped to the book:
    books share no continuity. Names come only through `ALIAS_OF`; an entity with no
    alias raises. Writing chapter 4 does not re-scan chapter 3 (re-writing is free).
    """
    from backend.canon.spine import EntityNames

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
    # Imported here: `spine` imports this module, so module scope would be a cycle.
    from backend.canon.cooccurrence import (
        co_occurrence_counts,
        plan_co_occurrences,
        widest_sentence,
    )
    from backend.canon.spine import scan_mentions

    existing = tx.run(
        _CHAPTER_ENTITIES + "RETURN count(n) AS c",
        {"slug": chapter_slug, "plane": CANON_PLANE},
    ).single()["c"]

    deleted_nodes = deleted_edges = 0
    if existing and not replace:
        raise ChapterAlreadyWritten(chapter_slug, existing)
    if replace:
        deleted_nodes, deleted_edges = _delete_chapter(tx, chapter_slug)

    for node in nodes:
        _write_node(tx, node)
    for alias in aliases:
        _write_alias(tx, alias)
    tx.run(_BACKFILL_ALIASES, {"plane": CANON_PLANE})
    _write_spine(tx, spine)
    for edge in edges:
        _write_edge(tx, edge)

    # This chapter's book, read off node ids (`mint_id` takes the scheme; section ids
    # may not). Empty means unfiltered: a chapter minting no nodes scans earlier ones.
    book_prefix = f"{nodes[0].id.split(':', 1)[0]}:" if nodes else ""
    entities = _known_entities(tx, book_prefix)
    mentions = scan_mentions(spine.sections, entities, chapter_slug)
    for mention in mentions:
        _write_mention(tx, mention)

    co_occurrences = plan_co_occurrences(spine.sections, mentions)
    for co_occurrence in co_occurrences:
        _write_co_occurrence(tx, co_occurrence)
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
        "minted_without_mention": _minted_without_mention(nodes, mentions),
        "deleted_nodes": deleted_nodes,
        "deleted_edges": deleted_edges,
    }


def _minted_without_mention(nodes: list["WriteNode"], mentions) -> list[str]:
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
    from backend.canon.spine import mention_counts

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
    `_BACKFILL_ALIASES` regardless.
    """
    return session.execute_write(
        _write_tx, chapter_slug, nodes, edges, spine, aliases or [], replace
    )
