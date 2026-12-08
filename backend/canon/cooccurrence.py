"""Which entities the book names in the same sentence.

    (:Mention)-[:CO_OCCURS_WITH]->(:Entity)

The span rule is imported from `passage.sentence_bounds`, never restated, so an
edge's passage always contains both names. Records the co-occurrence and infers
nothing: no relationship type, weight or `status`, since it is arithmetic over
offsets. Pair count is quadratic in span width, so it is printed on every write.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from backend.canon.passage import derive_passage, sentence_bounds
from backend.canon.spine import WriteMention, WriteSection


@dataclass(frozen=True, order=True)
class CoOccurrence:
    """One mention, and one other entity its sentence also names.

    Mention end holds the evidence (section and offset); the entity end is
    global. Frozen and ordered: one row per (mention, entity), compared by value.
    """

    mention_id: str
    entity_id: str


def plan_co_occurrences(
    sections: Iterable[WriteSection], mentions: Iterable[WriteMention]
) -> list[CoOccurrence]:
    """Every (mention, entity) pair the sentences support, in a stable order.

    No self-pairs; one pair per (mention, entity), not per sentence; pairing is
    mutual, so the over-cap window cannot record one direction of a symmetric
    fact. A mention whose section is missing RAISES: a silent skip loses edges.
    """
    text_by_section = {section.id: section.text for section in sections}

    in_section: dict[str, list[WriteMention]] = {}
    for mention in mentions:
        if mention.section_id not in text_by_section:
            raise ValueError(
                f"no section {mention.section_id!r} for mention {mention.id!r}"
            )
        in_section.setdefault(mention.section_id, []).append(mention)

    planned: list[CoOccurrence] = []
    for section_id, here in sorted(in_section.items()):
        text = text_by_section[section_id]
        # Once per OFFSET rather than once per pair: the span depends only on it.
        spans = {
            mention.id: [sentence_bounds(text, o) for o in mention.offsets]
            for mention in here
        }
        ordered = sorted(here, key=lambda m: m.id)
        for mention in ordered:
            for other in ordered:
                if other.entity_id == mention.entity_id:
                    continue
                if _share_a_sentence(
                    spans[mention.id], mention.offsets,
                    spans[other.id], other.offsets,
                ):
                    planned.append(
                        CoOccurrence(mention_id=mention.id, entity_id=other.entity_id)
                    )
    return planned


def _share_a_sentence(
    spans: list[tuple[int, int]],
    offsets: tuple[int, ...],
    other_spans: list[tuple[int, int]],
    other_offsets: tuple[int, ...],
) -> bool:
    """Does ANY sentence of one hold ANY naming of the other? Checked both ways.

    A bool, not the matching spans: at most one pair per (mention, entity).
    """
    return any(
        low <= other < high for low, high in spans for other in other_offsets
    ) or any(
        low <= own < high for low, high in other_spans for own in offsets
    )


def co_occurrence_counts(
    planned: Iterable[CoOccurrence], names_by_id: Mapping[str, str]
) -> list[tuple[str, int]]:
    """`(name, pairs)` for the entities most sentences reach, most first.

    A ranking exposes common nouns promoted to entities. Counts the incoming
    end; ties broken by name so the order is total.
    """
    counts = Counter(pair.entity_id for pair in planned)
    return sorted(
        ((names_by_id.get(entity_id, entity_id), count) for entity_id, count in counts.items()),
        key=lambda pair: (-pair[1], pair[0]),
    )


@dataclass(frozen=True)
class WidestSentence:
    """The single sentence that pairs the most entities, and its passage.

    The quadratic term to watch: a loose boundary shows up here first as a
    "sentence" naming eight things. `passage` lets a reader judge it directly.
    """

    entities: int
    passage: str
    names: tuple[str, ...]


def widest_sentence(
    sections: Iterable[WriteSection],
    mentions: Iterable[WriteMention],
    planned: Iterable[CoOccurrence],
    names_by_id: Mapping[str, str],
) -> WidestSentence | None:
    """The densest sentence in this chapter, or None if nothing paired.

    Re-scans per sentence rather than reading the plan: a mention's partners are
    a union across all its offsets, not one sentence. Same `sentence_bounds`,
    so it cannot drift from the plan.
    """
    text_by_section = {section.id: section.text for section in sections}
    in_section: dict[str, list[WriteMention]] = {}
    for mention in mentions:
        in_section.setdefault(mention.section_id, []).append(mention)

    best: WidestSentence | None = None
    for section_id, here in sorted(in_section.items()):
        text = text_by_section[section_id]
        for mention in sorted(here, key=lambda m: m.id):
            for offset in mention.offsets:
                low, high = sentence_bounds(text, offset)
                named = {
                    other.entity_id
                    for other in here
                    if any(low <= o < high for o in other.offsets)
                }
                if len(named) < 2 or (best and len(named) <= best.entities):
                    continue
                best = WidestSentence(
                    entities=len(named),
                    passage=derive_passage(text, offset),
                    names=tuple(sorted(
                        names_by_id.get(entity_id, entity_id) for entity_id in named
                    )),
                )
    return best
