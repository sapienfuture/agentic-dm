"""What a chapter write is made of: nodes, edges, and the count of what was dropped."""

from dataclasses import dataclass, field

from backend.canon.ids import ACCEPTED, CANON_PLANE, CONFLICTED, PROPOSED
from backend.canon.structure import STRUCTURAL_EVIDENCE
from backend.graph.schema import (
    ARTIFACT_LABEL,
    CANON_ENTITY_TYPES,
    LAYER_MAP,
    EntityType,
    LocationSubtype,
    RelationshipType,
)

#: Labels a canon node may carry beside `:Entity`. Interpolated into Cypher: an allowlist.
CANON_LABELS: frozenset[str] = frozenset(t.value for t in CANON_ENTITY_TYPES)

LOCATION_SUBTYPE_LABELS: frozenset[str] = frozenset(s.value for s in LocationSubtype)
LOCATION_LABEL = EntityType.LOCATION.value  # only these nodes take a rung
ITEM_LABEL = EntityType.ITEM.value  # only these nodes take `:Artifact`


@dataclass(frozen=True)
class WriteNode:
    """One canon entity, with its id already minted."""

    id: str
    name: str
    entity_types: tuple[str, ...]  # every type any candidate gave it: all become labels
    chapter_slug: str  # bookkeeping, not a property of a global entity
    votes: int = 0
    status: str = PROPOSED  # ACCEPTED only when the book keys it or an accepted edge attaches
    location_subtype: str = ""  # one rung or none: rungs are one ladder, never defaulted
    is_artifact: bool = False  # only when the authored seed says so

    @property
    def labels(self) -> tuple[str, ...]:
        """Labels beside `:Entity`, sorted; a non-canon type confers none (Cypher allowlist)."""
        return tuple(sorted(t for t in self.entity_types if t in CANON_LABELS))

    @property
    def subtype_label(self) -> str:
        """The rung's label, or `""`. Apart from `labels`: a rung replaces the previous one."""
        if LOCATION_LABEL not in self.labels:
            return ""
        return self.location_subtype if self.location_subtype in LOCATION_SUBTYPE_LABELS else ""

    @property
    def artifact_label(self) -> str:
        """`:Artifact`, or `""`. No allowlist needed: the seed only selects which ITEM."""
        return ARTIFACT_LABEL if self.is_artifact and ITEM_LABEL in self.labels else ""

    @property
    def properties(self) -> dict:
        """What lands on the node (`id` is the MERGE key). Labels are the type; each
        appearance is a `:Mention`; `display_name` lets one caption rule fit every node.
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
    endpoint_resolved: str = ""  # "constraint" when domain/range picked a disputed endpoint
    conflict: str = ""  # comma-joined types this edge contradicts between these endpoints
    conflicted: bool = False  # a PROPOSED edge that lost to an ACCEPTED one

    @property
    def status(self) -> str:
        """`accepted` | `proposed` | `conflicted`, derived from `evidence` so it cannot drift."""
        if self.conflicted:
            return CONFLICTED
        return ACCEPTED if self.evidence.strip() == STRUCTURAL_EVIDENCE else PROPOSED

    @property
    def properties(self) -> dict:
        """What lands on the relationship; `layer` from LAYER_MAP, absent when it maps to None."""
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
