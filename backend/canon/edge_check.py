"""Does the sentence the extractor cited actually say what the edge claims?

Checkable because the extractor stored the sentence it read, so a verdict is about
a claim and its stated evidence. The judge may not use what it knows about D&D: a
true claim the sentence does not make is still `unsupported`.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

#: A fixed set, because free text can't be counted into a rate.
SUPPORTED = "supported"
UNSUPPORTED = "unsupported"
REVERSED = "reversed"
UNCLEAR = "unclear"
VERDICTS = frozenset({SUPPORTED, UNSUPPORTED, REVERSED, UNCLEAR})


@dataclass(frozen=True)
class Verdict:
    """One edge, judged against its own evidence."""

    key: str
    verdict: str
    why: str = ""

    @property
    def wrong(self) -> bool:
        """`reversed` counts as wrong: pointing the wrong way states a different fact."""
        return self.verdict in {UNSUPPORTED, REVERSED}


PROMPT = """\
Each item below is a claim an extractor made about a D&D adventure, and the
sentence it read when it made the claim.

For each, judge ONLY whether that sentence supports that claim:

- supported   the sentence states the claim, or plainly implies it
- reversed    the sentence states this relationship the OTHER WAY round
- unsupported the sentence does not state the claim
- unclear     the sentence is too vague or truncated to tell

Judge the SENTENCE, not the adventure. If you happen to know the claim is true
but this sentence does not say it, that is `unsupported`. If the sentence
mentions both things without relating them the way the claim does, that is
`unsupported` too -- appearing together is not a relationship.

Items:
{items}

Return JSON: {{"verdicts": [{{"key": "...", "verdict": "...", "why": "..."}}]}}
`why` is at most twelve words. Every key above must appear exactly once.
"""


def render(edges: Iterable[dict]) -> str:
    """The items block. `key` is what ties a verdict back to its edge."""
    lines = []
    for edge in edges:
        lines.append(
            f"key: {edge['key']}\n"
            f"  claim: {edge['source']} -{edge['rel_type']}-> {edge['target']}\n"
            f"  sentence: {edge['evidence']}"
        )
    return "\n\n".join(lines)


def parse(payload: str, offered: Iterable[str]) -> tuple[list[Verdict], list[str]]:
    """Read one response. Returns `(verdicts, refusals)`.

    Unknown keys and non-verdict words are refused: the model left the form.
    """
    try:
        raw = json.loads(payload)
    except json.JSONDecodeError as exc:
        return [], [f"unparseable response: {exc}"]

    allowed = set(offered)
    seen: set[str] = set()
    verdicts: list[Verdict] = []
    refused: list[str] = []
    for entry in raw.get("verdicts") or []:
        key, verdict = entry.get("key", ""), entry.get("verdict", "")
        if key not in allowed:
            refused.append(f"verdict for a key nobody asked about: {key!r}")
            continue
        if verdict not in VERDICTS:
            refused.append(f"{key}: {verdict!r} is not a verdict")
            continue
        if key in seen:
            refused.append(f"{key}: judged twice")
            continue
        seen.add(key)
        verdicts.append(Verdict(key=key, verdict=verdict, why=entry.get("why", "")))

    # An edge asked about and not answered is a MISSING measurement, not a pass.
    for key in sorted(allowed - seen):
        refused.append(f"{key}: no verdict returned")
    return verdicts, refused


def precision(verdicts: Iterable[Verdict]) -> dict:
    """Counts and a supported-rate; `unclear` is excluded, as it says nothing about edges."""
    counted = list(verdicts)
    tally = {v: sum(1 for x in counted if x.verdict == v) for v in sorted(VERDICTS)}
    decided = len(counted) - tally[UNCLEAR]
    tally["decided"] = decided
    tally["supported_rate"] = (tally[SUPPORTED] / decided) if decided else None
    return tally
