"""Scoring math for the speech eval: word, speaker and lag error, and the baseline file."""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from pathlib import Path

#: The only keys a baseline may hold. Every value is a number.
METRIC_NAMES = (
    "ptt_word_error",
    "ptt_seconds_per_clip",
    "table_word_error",
    "table_speaker_error",
    "table_lag_seconds",
)

#: Plan targets, "at most" each. A metric over its limit fails the run.
THRESHOLDS = {
    "ptt_word_error": 0.10,
    "ptt_seconds_per_clip": 2.0,
    "table_word_error": 0.20,
    "table_speaker_error": 0.25,
    "table_lag_seconds": 3.0,
}

FRAME = 0.1
MAX_EXACT_SPEAKERS = 7


@dataclass(frozen=True)
class Span:
    """Who spoke from start to end, in seconds."""

    speaker: str
    start: float
    end: float


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(edit distance, reference word count) over lowercase words without punctuation."""
    ref, hyp = words(reference), words(hypothesis)
    row = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        prev, row[0] = row[0], i
        for j, h in enumerate(hyp, start=1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (r != h))
    return row[len(hyp)], len(ref)


def word_error_rate(reference: str, hypothesis: str) -> float:
    errors, total = word_errors(reference, hypothesis)
    if total == 0:
        return 0.0 if errors == 0 else 1.0
    return errors / total


def _frames(spans: list[Span], count: int) -> list[str | None]:
    labels: list[str | None] = [None] * count
    for span in spans:
        first = int(round(span.start / FRAME))
        last = min(count, int(round(span.end / FRAME)))
        for index in range(first, last):
            labels[index] = span.speaker
    return labels


def speaker_error_rate(reference: list[Span], hypothesis: list[Span]) -> float:
    """Share of labeled speech time given to the wrong speaker or to nobody.

    Engine labels have no names, so each is mapped to a reference name by the
    assignment that leaves the fewest errors. Time outside the labeled spans is
    not scored.
    """
    if not reference:
        return 0.0
    count = int(round(max(span.end for span in reference) / FRAME)) + 1
    ref_frames = _frames(reference, count)
    hyp_frames = _frames(hypothesis, count)
    scored = [i for i, name in enumerate(ref_frames) if name is not None]
    if not scored:
        return 0.0
    overlap: dict[tuple[str, str], int] = {}
    for i in scored:
        if hyp_frames[i] is not None:
            key = (hyp_frames[i], ref_frames[i])
            overlap[key] = overlap.get(key, 0) + 1
    hyp_names = sorted({h for h, _ in overlap})
    ref_names = sorted({r for _, r in overlap})
    best = _best_matches(overlap, hyp_names, ref_names)
    return (len(scored) - best) / len(scored)


def _best_matches(overlap, hyp_names, ref_names) -> int:
    if len(hyp_names) > MAX_EXACT_SPEAKERS or len(ref_names) > MAX_EXACT_SPEAKERS:
        used_h: set[str] = set()
        used_r: set[str] = set()
        total = 0
        for (h, r), n in sorted(overlap.items(), key=lambda kv: -kv[1]):
            if h not in used_h and r not in used_r:
                used_h.add(h)
                used_r.add(r)
                total += n
        return total
    best = 0
    size = min(len(hyp_names), len(ref_names))
    for hyps in itertools.permutations(hyp_names, size):
        for refs in itertools.permutations(ref_names, size):
            total = sum(overlap.get(pair, 0) for pair in zip(hyps, refs, strict=True))
            best = max(best, total)
    return best


def mean_lag(arrivals: list[tuple[float, float]]) -> float:
    """Mean seconds between the end of a line's audio and the moment it came back.

    Each pair is (line end in audio seconds, seconds since feeding began).
    Never negative: a line cannot arrive before its audio was heard.
    """
    if not arrivals:
        return 0.0
    return sum(max(0.0, arrived - end) for end, arrived in arrivals) / len(arrivals)


def check_metrics(metrics: dict[str, float]) -> None:
    for name, value in metrics.items():
        if name not in METRIC_NAMES:
            raise ValueError(f"not a metric name: {name!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"metric {name!r} must be a number")


def write_baseline(path: Path, metrics: dict[str, float]) -> None:
    """Write numbers only: no text, file names or labels can reach the file."""
    check_metrics(metrics)
    path.parent.mkdir(parents=True, exist_ok=True)
    rounded = {name: round(float(metrics[name]), 4) for name in sorted(metrics)}
    path.write_text(json.dumps(rounded, indent=1) + "\n")


def read_baseline(path: Path) -> dict[str, float]:
    metrics = json.loads(path.read_text())
    check_metrics(metrics)
    return metrics


def failures(metrics: dict[str, float]) -> list[str]:
    """Metrics over their plan limit."""
    return [n for n, v in metrics.items() if n in THRESHOLDS and v > THRESHOLDS[n]]


def worse_than(before: dict[str, float], after: dict[str, float]) -> list[str]:
    """Metrics in both runs where lower is better and the later run is higher."""
    return [n for n in after if n in before and round(after[n], 4) > round(before[n], 4)]
