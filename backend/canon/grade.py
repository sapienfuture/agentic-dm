"""Score extracted candidates against a hand-authored golden subset.

Recall only: the golden set is not exhaustive, so unmatched candidates are listed
for spot-check, never scored. Matching is type-aware but recall-only metrics
cannot rank extractors (more candidates never lose credit). Read the numbers as
"did it find the key's entities", never "is this better" or "are these edges true".
"""

import re

from backend.canon.models import CandidateEdge, CandidateNode, GradeReport
from backend.graph.schema import EntityType

_PUNCT = re.compile(r"[^a-z0-9 ]")
_ARTICLE = re.compile(r"^(the|a|an) ")
_SPACE = re.compile(r"\s+")

_ENTITY_TYPE_VALUES = {t.value for t in EntityType}


def normalize_name(name: str) -> str:
    """Fold a name for comparison. Loose on purpose; canonical naming is stage 2b."""
    folded = _PUNCT.sub("", name.lower())
    folded = _SPACE.sub(" ", folded).strip()
    return _ARTICLE.sub("", folded)


def names_match(candidate: str, golden: str) -> bool:
    """True when a candidate name refers to the same entity as a golden name.

    Equal after folding, or one's tokens a strict subset of the other's ("strahd"
    in "strahd von zarovich"). Subset, not substring, and deliberately not fuzzy:
    a typo is a defect to surface. Type agreement is checked separately.
    """
    a, b = normalize_name(candidate), normalize_name(golden)
    if a == b:
        return True
    if not a or not b:
        return False

    a_tokens, b_tokens = set(a.split()), set(b.split())
    return a_tokens < b_tokens or b_tokens < a_tokens


def _entry_id(entry: dict) -> str:
    """The golden entry's id, falling back to its name when it declares none."""
    return entry.get("id", entry.get("name", ""))


def golden_entity_type(entry: dict) -> str:
    """The entity type a golden node's id (`<book>:<type>:<slug>`) declares, upper-cased.

    Raises rather than degrading: an "unknown matches anything" fallback would
    credit untyped candidates for a shared name. Fix the key instead.
    """
    entry_id = _entry_id(entry)
    segments = entry_id.split(":")
    if len(segments) != 3:
        raise ValueError(
            f"golden id {entry_id!r} is not <book>:<type>:<slug> -- "
            "matching is type-aware and an id with no type segment cannot be graded"
        )
    declared = segments[1].strip().upper()
    if declared not in _ENTITY_TYPE_VALUES:
        raise ValueError(
            f"golden id {entry_id!r} declares entity type {segments[1]!r}, "
            "which is not a member of EntityType"
        )
    return declared


def _candidate_type(entity_type: str) -> str:
    return (entity_type or "").strip().upper()


def _golden_node_names(entry: dict) -> set[str]:
    """Every name a candidate may legitimately use for this golden node."""
    names = {entry.get("name", "")}
    names.update(entry.get("aliases", []) or [])
    return {normalize_name(n) for n in names if n}


def _find_collisions(golden_nodes: list[dict]) -> list[str]:
    """Golden node entries of the SAME TYPE whose normalized names overlap.

    Such a collision silently inflates recall; this only surfaces it for a human.
    """
    # (normalized name, type) -> {entry id -> the raw name/alias strings that fold to it}
    claimants: dict[tuple[str, str], dict[str, set[str]]] = {}
    for entry in golden_nodes:
        entry_id = _entry_id(entry)
        entity_type = golden_entity_type(entry)
        raw_names = [entry.get("name", ""), *(entry.get("aliases", []) or [])]
        for raw in raw_names:
            if not raw:
                continue
            key = (normalize_name(raw), entity_type)
            claimants.setdefault(key, {}).setdefault(entry_id, set()).add(raw)

    collisions: list[str] = []
    for (normalized, entity_type), by_entry in sorted(claimants.items()):
        if len(by_entry) > 1:
            labels = sorted({raw for raws in by_entry.values() for raw in raws})
            collisions.append(f"{normalized} ({entity_type}) <- {', '.join(labels)}")
    return collisions


def _matching_golden_ids(name: str, types: set[str], golden_nodes: list[dict]) -> set[str]:
    """Every golden node id that `name`, carrying one of `types`, matches.

    An endpoint with no type (`types` empty) matches nothing.
    """
    hits: set[str] = set()
    for entry in golden_nodes:
        if golden_entity_type(entry) not in types:
            continue
        if any(names_match(name, acc) for acc in _golden_node_names(entry)):
            hits.add(_entry_id(entry))
    return hits


def golden_as_candidates(golden: dict) -> tuple[list[CandidateNode], list[CandidateEdge]]:
    """The golden subset restated as a perfect-by-construction candidate set: the ceiling."""
    by_id = {_entry_id(entry): entry for entry in golden.get("nodes", [])}
    nodes = [
        CandidateNode(name=entry.get("name", ""), entity_type=golden_entity_type(entry))
        for entry in golden.get("nodes", [])
    ]
    edges = [
        CandidateEdge(
            source_name=by_id[entry["source"]].get("name", ""),
            target_name=by_id[entry["target"]].get("name", ""),
            rel_type=entry["type"],
        )
        for entry in golden.get("edges", [])
        if entry["source"] in by_id and entry["target"] in by_id
    ]
    return nodes, edges


def ceiling(golden: dict) -> tuple[float, float]:
    """The best `(node, edge)` unambiguous recall this golden subset admits.

    Below 1.0 is a defect in the KEY: two same-type entries are indistinguishable.
    """
    nodes, edges = golden_as_candidates(golden)
    report = _grade(nodes, edges, golden, 1.0, 1.0)
    return report.node_recall_unambiguous, report.edge_recall_unambiguous


def grade(
    nodes: list[CandidateNode],
    edges: list[CandidateEdge],
    golden: dict,
) -> GradeReport:
    """Score candidates against a golden subset.

    Loose recall credits any matching candidate; unambiguous recall only credits
    a golden entry matched by a candidate that matches nothing else (a lower
    bound). Both are bounded by `ceiling(golden)`, reported alongside.
    """
    node_ceiling, edge_ceiling = ceiling(golden)
    return _grade(nodes, edges, golden, node_ceiling, edge_ceiling)


def _grade(
    nodes: list[CandidateNode],
    edges: list[CandidateEdge],
    golden: dict,
    node_ceiling: float,
    edge_ceiling: float,
) -> GradeReport:
    """The scoring itself, split from `grade` so `ceiling` can reuse it without recursion."""
    golden_nodes = golden.get("nodes", [])
    golden_edges = golden.get("edges", [])

    # id -> the golden entry, so edges can resolve endpoints to a name AND a type
    by_id = {_entry_id(n): n for n in golden_nodes}

    # A candidate is a (name, type) pair: the same name carrying a different type
    # is a different claim, and only one of them can be right.
    candidate_keys = {(normalize_name(c.name), _candidate_type(c.entity_type)) for c in nodes}
    # normalized name -> every type some candidate node gave it. A name never
    # extracted as a node is untyped and matches nothing.
    types_by_name: dict[str, set[str]] = {}
    for c in nodes:
        types_by_name.setdefault(normalize_name(c.name), set()).add(_candidate_type(c.entity_type))

    missing_nodes: list[str] = []
    # (normalized candidate name, type) -> golden ids it matched, to surface ambiguity.
    candidate_hits: dict[tuple[str, str], set[str]] = {}
    for entry in golden_nodes:
        entry_id = _entry_id(entry)
        entity_type = golden_entity_type(entry)
        acceptable = _golden_node_names(entry)
        hit = False
        for cand, cand_type in candidate_keys:
            if cand_type != entity_type:
                continue
            if any(names_match(cand, acc) for acc in acceptable):
                candidate_hits.setdefault((cand, cand_type), set()).add(entry_id)
                hit = True
        if not hit:
            missing_nodes.append(entry.get("name", entry_id))

    matched_keys = set(candidate_hits)
    unmatched_nodes = [
        c.name
        for c in nodes
        if (normalize_name(c.name), _candidate_type(c.entity_type)) not in matched_keys
    ]

    node_collisions = [
        f"{cand} ({cand_type}) matches {', '.join(sorted(ids))}"
        for (cand, cand_type), ids in sorted(candidate_hits.items())
        if len(ids) > 1
    ]

    # A golden entry counts toward the unambiguous number only if some
    # candidate matched it and ONLY it (candidate_hits[key] has size 1).
    unambiguously_credited_ids = {
        entry_id for ids in candidate_hits.values() if len(ids) == 1 for entry_id in ids
    }
    missing_nodes_unambiguous = sum(
        1 for entry in golden_nodes if _entry_id(entry) not in unambiguously_credited_ids
    )

    def _endpoint_matches(name: str, golden_id: str) -> bool:
        """True when `name`, as extracted, can stand for that golden node.

        Type-aware like the node side: an untyped endpoint is not evidence.
        """
        entry = by_id.get(golden_id)
        if entry is None:
            return False
        if golden_entity_type(entry) not in types_by_name.get(normalize_name(name), set()):
            return False
        return any(names_match(name, acc) for acc in _golden_node_names(entry))

    missing_edges: list[str] = []
    matched_edge_indices: set[int] = set()
    # Every (golden edge label, candidate edge index) credit, for the ambiguity check.
    credit_pairs: list[tuple[str, int]] = []
    for entry in golden_edges:
        label = f"{entry['source']} -{entry['type']}-> {entry['target']}"
        hit = False
        for i, e in enumerate(edges):
            if e.rel_type != entry["type"]:
                continue
            if _endpoint_matches(e.source_name, entry["source"]) and _endpoint_matches(
                e.target_name, entry["target"]
            ):
                matched_edge_indices.add(i)
                credit_pairs.append((label, i))
                hit = True
        if not hit:
            missing_edges.append(label)

    unmatched_edges = [
        f"{e.source_name} -{e.rel_type}-> {e.target_name}"
        for i, e in enumerate(edges)
        if i not in matched_edge_indices
    ]

    def _endpoint_ambiguous(e: CandidateEdge) -> bool:
        for name in (e.source_name, e.target_name):
            types = types_by_name.get(normalize_name(name), set())
            if len(_matching_golden_ids(name, types, golden_nodes)) > 1:
                return True
        return False

    # One report: a candidate edge satisfying several golden edges does so
    # because an endpoint is ambiguous.
    edge_collisions = [
        f"{label} credited via ambiguous endpoint match"
        for label in sorted({label for label, i in credit_pairs if _endpoint_ambiguous(edges[i])})
    ]

    # Unambiguous edge credit needs neither endpoint name ambiguous against the
    # whole golden node set: a lower bound that can fail on a reused name alone.
    unambiguously_credited_labels = {
        label for label, i in credit_pairs if not _endpoint_ambiguous(edges[i])
    }

    return GradeReport(
        node_recall=_recall(len(golden_nodes) - len(missing_nodes), len(golden_nodes)),
        edge_recall=_recall(len(golden_edges) - len(missing_edges), len(golden_edges)),
        node_recall_unambiguous=_recall(
            len(golden_nodes) - missing_nodes_unambiguous, len(golden_nodes)
        ),
        edge_recall_unambiguous=_recall(len(unambiguously_credited_labels), len(golden_edges)),
        node_ceiling=node_ceiling,
        edge_ceiling=edge_ceiling,
        missing_nodes=missing_nodes,
        missing_edges=missing_edges,
        unmatched_nodes=unmatched_nodes,
        unmatched_edges=unmatched_edges,
        collisions=_find_collisions(golden_nodes) + node_collisions,
        edge_collisions=edge_collisions,
    )


def _recall(hits: int, total: int) -> float:
    """An empty golden set scores 1.0: nothing was asked for, nothing was missed."""
    return 1.0 if total == 0 else hits / total
