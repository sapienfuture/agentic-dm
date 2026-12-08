"""Keep the LLM candidates that recur across independent extraction samples.

Extraction is sampled, so keep what more than one seed found. Only LLM candidates
are voted on; structural edges are deterministic and derived once, after this runs.
Duplicate shape depends on `--samples`: 1 bypasses this module (within-section
duplicates, `votes: 0`); N > 1 collapses each key to one record with its votes.
Consumers must read `run.samples` rather than infer the shape from the rows.
"""
from collections.abc import Callable, Iterable
from dataclasses import replace

from backend.canon.models import CandidateEdge, CandidateNode

# Section-scoped so one name in two rooms can't vote for itself; type-scoped
# because a QUEST can share a LOCATION's name.
NodeKey = tuple[str, str, int]
# Direction and type are identity: an inverted or retyped edge is a different claim.
EdgeKey = tuple[str, str, str, int]

Sample = tuple[list[CandidateNode], list[CandidateEdge]]


def normalize(name: str) -> str:
    """Fold a name for vote identity: lowercase and strip, nothing cleverer.

    Not `grade.normalize_name`: extraction must not import its scorer, and a looser
    fold would decide entity identity before voting (stage 2b's job).
    """
    return name.strip().lower()


def node_key(node: CandidateNode) -> NodeKey:
    return (normalize(node.name), node.entity_type, node.section_index)


def edge_key(edge: CandidateEdge) -> EdgeKey:
    return (
        normalize(edge.source_name),
        normalize(edge.target_name),
        edge.rel_type,
        edge.section_index,
    )


def _tally[T, K](per_sample: Iterable[list[T]], key: Callable[[T], K]) -> dict[K, tuple[T, int]]:
    """First-seen record and vote count for every distinct candidate, in first-seen order.

    Repeats within one sample count once, or one sample could clear k on its own.
    """
    tally: dict[K, tuple[T, int]] = {}
    for items in per_sample:
        counted: set[K] = set()
        for item in items:
            k = key(item)
            if k in counted:
                continue
            counted.add(k)
            first, votes = tally.get(k, (item, 0))
            tally[k] = (first, votes + 1)
    return tally


def _survivors[T, K](
    per_sample: Iterable[list[T]], key: Callable[[T], K], threshold: int
) -> list[T]:
    return [
        replace(first, votes=votes)  # never mutates the input samples
        for first, votes in _tally(per_sample, key).values()
        if votes >= threshold
    ]


def consense(
    samples: list[Sample],
    node_k: int,
    edge_k: int,
) -> tuple[list[CandidateNode], list[CandidateEdge]]:
    """The candidates at least `k` distinct samples produced, carrying their votes.

    The caller must exclude runs with any failed call: a truncated sample makes its
    candidates look rarer than they are.
    """
    if node_k < 1 or edge_k < 1:
        raise ValueError(f"k must be at least 1, got node_k={node_k}, edge_k={edge_k}")
    return (
        _survivors((nodes for nodes, _ in samples), node_key, node_k),
        _survivors((edges for _, edges in samples), edge_key, edge_k),
    )


def vote_histograms(samples: list[Sample]) -> tuple[dict[int, int], dict[int, int]]:
    """`{votes: how many candidates got that many}`, for nodes and edges, at no threshold.

    Unthresholded because it is the evidence for choosing k.
    """

    def histogram[T, K](per_sample: Iterable[list[T]], key: Callable[[T], K]) -> dict[int, int]:
        counts: dict[int, int] = {}
        for _, votes in _tally(per_sample, key).values():
            counts[votes] = counts.get(votes, 0) + 1
        return counts

    return (
        histogram((nodes for nodes, _ in samples), node_key),
        histogram((edges for _, edges in samples), edge_key),
    )


def format_votes(histogram: dict[int, int]) -> str:
    """`5:41  4:12  3:9  2:15  1:63` -- most-agreed first."""
    return "  ".join(f"{votes}:{count}" for votes, count in sorted(histogram.items(), reverse=True))
