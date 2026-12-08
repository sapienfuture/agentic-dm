"""Flag extracted edges that are impossible by TYPE, not merely false in fact.

Free precision signal from `entity_type` alone. Two rules: an UNKNOWN endpoint
type is unchecked, never violating (structural edges carry no node types and are
the most reliable layer), and a reversal is DETECTED, never PERFORMED: repairing
it would manufacture an edge the model never proposed.
"""

from collections import Counter
from dataclasses import dataclass, field

from backend.canon.models import CandidateEdge, CandidateNode
from backend.graph.schema import (
    MUTUALLY_EXCLUSIVE,
    RELATIONSHIP_DOMAIN_RANGE,
    EntityType,
    RelationshipType,
)

#: `Violation.reason` for a mutual-exclusion conflict, distinct from the
#: domain/range family ("domain" | "range" | "both").
EXCLUSIVE_REASON = "exclusive"


@dataclass(frozen=True)
class Violation:
    """One edge the ontology forbids, by its endpoint types or by its company.

    `reason`: "domain" | "range" | "both" for the type table, `EXCLUSIVE_REASON`
    for a contradicting edge; never sum the two. Types are `""` when unknown (an
    unknown endpoint never causes a violation) and `"A|B"` when ambiguous; both
    `""` on an exclusion violation.
    """

    edge_index: int
    rel_type: str
    source_name: str
    target_name: str
    source_type: str
    target_type: str
    reason: str  # "domain" | "range" | "both"
    reversal_would_pass: bool


@dataclass(frozen=True)
class ConstraintReport:
    """Violations plus the denominators that make them readable.

    `checked` and `unchecked` partition the edges; without `unchecked` a run
    where almost nothing was typed would look clean.
    """

    violations: list[Violation] = field(default_factory=list)
    checked: int = 0
    unchecked: int = 0

    @property
    def reversals_would_pass(self) -> int:
        """How many violations would satisfy the table with endpoints swapped.

        On the report so the evidence for a future repair pass travels in the artifact.
        """
        return sum(1 for violation in self.violations if violation.reversal_would_pass)


def fold_name(name: str) -> str:
    """Case-insensitive on the stripped string, as `anchor_quests` folds names.

    Not `grade.normalize_name`: extraction must not depend on its scorer, and that
    fold is too loose. Shared with `classify.py` so both type endpoints alike.
    """
    return name.strip().casefold()


def types_by_name(nodes: list[CandidateNode]) -> dict[str, frozenset[EntityType]]:
    """Folded name -> every entity type some candidate node gave it.

    A SET: a QUEST may share a LOCATION's name. An undefined `entity_type`
    leaves the endpoint unknown.
    """
    types: dict[str, set[EntityType]] = {}
    for node in nodes:
        try:
            entity_type = EntityType(node.entity_type.strip())
        except ValueError:
            continue
        types.setdefault(fold_name(node.name), set()).add(entity_type)
    return {name: frozenset(found) for name, found in types.items()}


def _render(types: frozenset[EntityType]) -> str:
    return "|".join(sorted(t.value for t in types))


def _fits(types: frozenset[EntityType], allowed: frozenset[EntityType]) -> bool:
    """Whether an endpoint may stand here. Unknown always may; any one type of
    an ambiguous name suffices."""
    return not types or bool(types & allowed)


def report_edges(nodes: list[CandidateNode], edges: list[CandidateEdge]) -> ConstraintReport:
    """Check every edge's endpoint types against RELATIONSHIP_DOMAIN_RANGE.

    Types come from candidate NODES by folded name: no ids exist yet.
    """
    by_name = types_by_name(nodes)
    violations: list[Violation] = []
    checked = 0
    unchecked = 0

    for index, edge in enumerate(edges):
        try:
            constraint = RELATIONSHIP_DOMAIN_RANGE.get(RelationshipType(edge.rel_type.strip()))
        except ValueError:
            constraint = None
        source_types = by_name.get(fold_name(edge.source_name), frozenset())
        target_types = by_name.get(fold_name(edge.target_name), frozenset())

        # Nothing to say: an unconstrained type, or neither endpoint typed.
        if constraint is None or not (source_types or target_types):
            unchecked += 1
            continue

        checked += 1
        domain, range_ = constraint
        bad_domain = not _fits(source_types, domain)
        bad_range = not _fits(target_types, range_)
        if not (bad_domain or bad_range):
            continue

        violations.append(
            Violation(
                edge_index=index,
                rel_type=edge.rel_type,
                source_name=edge.source_name,
                target_name=edge.target_name,
                source_type=_render(source_types),
                target_type=_render(target_types),
                reason="both" if bad_domain and bad_range else "domain" if bad_domain else "range",
                # The same unknown-is-permitted rule, applied to the swap.
                reversal_would_pass=_fits(target_types, domain) and _fits(source_types, range_),
            )
        )

    return ConstraintReport(violations=violations, checked=checked, unchecked=unchecked)


def check_edges(nodes: list[CandidateNode], edges: list[CandidateEdge]) -> list[Violation]:
    """Just the violations, for callers that do not need the denominators."""
    return report_edges(nodes, edges).violations


#: rel type -> every type it contradicts, derived once from MUTUALLY_EXCLUSIVE
#: so there is only one authored table.
_EXCLUDES: dict[RelationshipType, frozenset[RelationshipType]] = {}
for _pair in MUTUALLY_EXCLUSIVE:
    for _rel in _pair:
        _EXCLUDES[_rel] = frozenset(_pair - {_rel}) | _EXCLUDES.get(_rel, frozenset())
del _pair, _rel


def exclusive_conflicts(
    triples: list[tuple[str, str, RelationshipType]],
) -> list[tuple[int, int]]:
    """Index pairs `(i, j)`, i < j, whose types contradict between one ORDERED pair.

    Endpoint keys are opaque: folded names before minting, ids in the writer
    (names are not unique in canon). One algorithm for both, so they cannot drift.
    ORDERED is the substance: CONTAINS plus its inverse LOCATED_IN is normal.
    Same type twice is a duplicate, never a conflict.
    """
    by_endpoints: dict[tuple[str, str], list[tuple[int, RelationshipType]]] = {}
    for index, (source, target, rel) in enumerate(triples):
        by_endpoints.setdefault((source, target), []).append((index, rel))

    conflicts: list[tuple[int, int]] = []
    for entries in by_endpoints.values():
        for position, (index, rel) in enumerate(entries):
            excluded = _EXCLUDES.get(rel)
            if not excluded:
                continue
            for other_index, other_rel in entries[position + 1 :]:
                if other_rel in excluded:
                    conflicts.append((index, other_index))
    return sorted(conflicts)


def check_exclusive(edges: list[CandidateEdge]) -> list[Violation]:
    """Report every edge taking part in a mutual-exclusion conflict.

    Two violations per conflict, both kept: which is right is for a human at
    gate G3, never decided automatically. Unknown rel types cannot conflict.
    Endpoint types are not consulted, and a reversal is meaningless here.
    """
    triples: list[tuple[str, str, RelationshipType]] = []
    parsed: list[int] = []
    for index, edge in enumerate(edges):
        try:
            rel = RelationshipType(edge.rel_type.strip())
        except ValueError:
            continue
        triples.append((fold_name(edge.source_name), fold_name(edge.target_name), rel))
        parsed.append(index)

    flagged: set[int] = set()
    for left, right in exclusive_conflicts(triples):
        flagged.update({parsed[left], parsed[right]})

    return [
        Violation(
            edge_index=index,
            rel_type=edges[index].rel_type,
            source_name=edges[index].source_name,
            target_name=edges[index].target_name,
            source_type="",
            target_type="",
            reason=EXCLUSIVE_REASON,
            reversal_would_pass=False,
        )
        for index in sorted(flagged)
    ]


def enforce(
    nodes: list[CandidateNode],
    edges: list[CandidateEdge],
    *,
    reject: bool,
) -> tuple[list[CandidateEdge], ConstraintReport]:
    """Returns `(surviving_edges, report)` -- the shape `anchor_quests` uses.

    `reject=False` (the default everywhere) returns the input untouched: silent
    filtering has hidden defects before. The report is identical either way.
    """
    report = report_edges(nodes, edges)
    if not reject:
        return edges, report
    violating = {v.edge_index for v in report.violations}
    return [edge for index, edge in enumerate(edges) if index not in violating], report


def format_report(report: ConstraintReport) -> str:
    """The block printed before the scores. Printed even when clean: a silent
    pass is indistinguishable from a check that never ran."""
    # Counter, not a fixed dict: an unknown reason must not raise a KeyError.
    reasons = Counter(violation.reason for violation in report.violations)
    return (
        f"  constraint violations: {len(report.violations)} of {report.checked} typed edges "
        f"(domain {reasons['domain']}, range {reasons['range']}, both {reasons['both']})\n"
        f"    of which reversal would pass: {report.reversals_would_pass}\n"
        f"  unchecked (endpoint type unknown): {report.unchecked}"
    )
