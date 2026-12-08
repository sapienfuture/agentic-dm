"""Stage B: re-decide an extracted pair's relationship in a focused call.

EXPERIMENT, NOT PIPELINE: nothing in `extract_canon.py` imports this. It tests
whether edge errors are typing failures a narrower call can fix. Invariants:
1. The original `rel_type` is never visible: edges differing only in type render
   the identical prompt (tested).
2. Endpoint order is alphabetical, not the extractor's, so direction isn't anchored.
3. Only type-legal relations are offered, so the constraint-violation rate is zero
   BY CONSTRUCTION, not evidence of better typing.
4. `NONE` is always offered and easy to choose; a self-pair is offered nothing.
Never raises: failures are per-pair non-answers, counted so they can't pose as declines.
"""
import asyncio
import json
import logging
from dataclasses import dataclass

from openai import AsyncOpenAI

from backend.canon.constraints import fold_name, types_by_name
from backend.canon.extract import EXTRACTION_MODEL, EXTRACTION_SEED
from backend.canon.models import CandidateEdge, CandidateNode
from backend.core.config import settings
from backend.graph.schema import (
    RELATIONSHIP_DOMAIN_RANGE,
    RELATIONSHIP_GLOSS,
    EntityType,
    RelationshipType,
)

logger = logging.getLogger(__name__)

#: A real decision, and the precision mechanism: counted, never discarded.
NONE_RELATION = "NONE"

#: No usable answer. Distinct from NONE_RELATION so a broken run can't count
#: silence as declines; counted in `RelationClassifier.failures`.
NO_ANSWER = ""

#: Pairs per call.
BATCH_SIZE = 10

_TYPE_SEPARATOR = "|"


@dataclass(frozen=True)
class Pair:
    """Two entities the extractor found together, and the evidence it quoted.

    No relationship type and no source endpoint (module invariants 1 and 2).
    Types are `"|"`-joined `EntityType` values, or `""` when untyped.
    """

    a_name: str
    a_type: str
    b_name: str
    b_type: str
    evidence: str
    section_heading: str
    chapter_slug: str
    section_index: int


@dataclass(frozen=True)
class Decision:
    """What stage B decided for one pair.

    Names are `""` for `NONE_RELATION` and `NO_ANSWER`. `confidence` is the model's
    word, lowercased; nothing branches on it.
    """

    source_name: str
    target_name: str
    rel_type: str
    confidence: str


def parse_types(spec: str) -> frozenset[EntityType]:
    """`"LOCATION|QUEST"` -> the two types. Unknown members are dropped.

    Empty means untyped, which is unconstrained: a typing failure must not forbid relations.
    """
    found: set[EntityType] = set()
    for part in spec.split(_TYPE_SEPARATOR):
        try:
            found.add(EntityType(part.strip()))
        except ValueError:
            continue
    return frozenset(found)


def render_types(types: frozenset[EntityType]) -> str:
    """The inverse of `parse_types`, sorted so a pair renders reproducibly."""
    return _TYPE_SEPARATOR.join(sorted(t.value for t in types))


def legal_relations(
    source_types: frozenset[EntityType], target_types: frozenset[EntityType]
) -> list[RelationshipType]:
    """Every relationship type whose domain and range admit `source -> target`.

    Sorted by name so the offered vocabulary is deterministic. An untyped side
    admits everything (see `parse_types`).
    """
    return sorted(
        (
            rel
            for rel, (domain, range_) in RELATIONSHIP_DOMAIN_RANGE.items()
            if (not source_types or source_types & domain)
            and (not target_types or target_types & range_)
        ),
        key=lambda rel: rel.value,
    )


def is_self_pair(pair: Pair) -> bool:
    """Whether both endpoints are the same entity, by the shared name fold."""
    return fold_name(pair.a_name) == fold_name(pair.b_name)


def offered_options(pair: Pair) -> list[tuple[str, str, RelationshipType]]:
    """Every `(source_name, target_name, rel_type)` the ontology allows here.

    Both directions, sorted by relation then source name, so no direction is
    systematically first. A self-pair gets `[]` here, so it can never be asked.
    """
    if is_self_pair(pair):
        return []
    a_types, b_types = parse_types(pair.a_type), parse_types(pair.b_type)
    options = {
        (pair.a_name, pair.b_name, rel) for rel in legal_relations(a_types, b_types)
    } | {(pair.b_name, pair.a_name, rel) for rel in legal_relations(b_types, a_types)}
    return sorted(options, key=lambda option: (option[2].value, option[0], option[1]))


def pair_from_edge(edge: CandidateEdge, by_name: dict[str, frozenset[EntityType]]) -> Pair:
    """The pair an edge is about, with direction and type lost: an edge and its reverse match."""
    endpoints = sorted(
        ((edge.source_name, by_name.get(fold_name(edge.source_name), frozenset())),
         (edge.target_name, by_name.get(fold_name(edge.target_name), frozenset()))),
        key=lambda endpoint: (fold_name(endpoint[0]), endpoint[0]),
    )
    (a_name, a_types), (b_name, b_types) = endpoints
    return Pair(
        a_name=a_name,
        a_type=render_types(a_types),
        b_name=b_name,
        b_type=render_types(b_types),
        evidence=edge.evidence,
        section_heading=edge.section_heading,
        chapter_slug=edge.chapter_slug,
        section_index=edge.section_index,
    )


def pairs_from_edges(nodes: list[CandidateNode], edges: list[CandidateEdge]) -> list[Pair]:
    """One pair per edge, in edge order, so decisions realign positionally."""
    by_name = types_by_name(nodes)
    return [pair_from_edge(edge, by_name) for edge in edges]


_INSTRUCTIONS = """\
You are re-reading relationships in a D&D sourcebook.

Each numbered item below gives two entities that were mentioned together, the
span of book text they were mentioned in, and the section it came from. For each
item, choose AT MOST ONE of the options listed under that item, or answer NONE.

MOST PAIRS OF ENTITIES MENTIONED NEAR EACH OTHER HAVE NO RELATIONSHIP. NONE is
the right answer whenever the evidence does not state one of the offered
relationships, and it is expected to be a common answer. Choose a relationship
only when the evidence asserts it; if the evidence merely makes one plausible,
answer NONE.

Judge only the quoted evidence, as written. Do not use outside knowledge of the
setting, and do not use the section heading as evidence -- it is context only.

Direction matters, and each option spells out which entity is the source. The
options listed for an item are the only ones permitted for it; an option not
listed is not available, however true it may seem.

Report your own confidence with each relationship:
  "clear"   - the evidence states the relationship outright
  "implied" - the evidence entails it without stating it
  "unsure"  - you are guessing; prefer NONE

Return JSON with exactly one answer per numbered item, every number answered
once and no numbers invented. Copy the option you choose EXACTLY as it is
written, without its explanation in brackets:
{"answers": [
  {"n": 1, "answer": "NONE"},
  {"n": 2, "answer": "Ismark -KNOWS-> Ireena", "confidence": "clear"}
]}
"""


def render_option(source: str, target: str, rel: RelationshipType) -> str:
    """The one wire form for an answer: exactly how the option is offered.

    Echoing the shown string allows exact matching against the offered set.
    """
    return f"{source} -{rel.value}-> {target}"


def _fold_option(text: str) -> str:
    """Whitespace-normalised and case-folded; the echo must still name an offered option."""
    return " ".join(text.split()).casefold()


def render_pair(number: int, pair: Pair) -> str:
    """One numbered item, options included. Never mentions any prior typing."""
    options = "\n".join(
        f"     - {render_option(source, target, rel)}   ({RELATIONSHIP_GLOSS[rel]})"
        for source, target, rel in offered_options(pair)
    )
    return (
        f"{number}. {pair.a_name} ({pair.a_type or 'type unknown'}) "
        f"and {pair.b_name} ({pair.b_type or 'type unknown'})\n"
        f"   Section: {pair.section_heading}\n"
        f"   Evidence: {pair.evidence}\n"
        f"   Options:\n{options}\n     - NONE\n"
    )


def render_prompt(batch: list[Pair]) -> str:
    """The full text sent for one batch. Exposed so a test can read it."""
    items = "\n".join(render_pair(i + 1, pair) for i, pair in enumerate(batch))
    return f"{_INSTRUCTIONS}\n--- ITEMS ---\n\n{items}"


class RelationClassifier:
    """Runs stage B over pairs. Never raises: a bad batch yields non-answers.

    Counters belong in any report. `failures` = `call_failures` (run) +
    `unanswered` (model skipped) + `off_vocabulary` (constraint biting), and must
    sit beside the decline rate. `self_loops` and `no_legal_relation` are declined
    without a call; `calls` and token counts are cost.
    """

    def __init__(
        self,
        client: AsyncOpenAI | None = None,
        model: str | None = None,
        concurrency: int = 8,
        temperature: float = 0.0,
        seed: int = EXTRACTION_SEED,
        batch_size: int = BATCH_SIZE,
    ):
        self.client = client or AsyncOpenAI(api_key=settings.openai_api_key)
        self.model = model or EXTRACTION_MODEL
        self.temperature = temperature
        self.seed = seed
        self.batch_size = batch_size
        self._semaphore = asyncio.Semaphore(concurrency)
        self.calls = 0
        self.call_failures = 0
        self.unanswered = 0
        self.off_vocabulary = 0
        self.self_loops = 0
        self.no_legal_relation = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @property
    def failures(self) -> int:
        """Every pair that got no usable answer, however it got there."""
        return self.call_failures + self.unanswered + self.off_vocabulary

    async def classify(self, pairs: list[Pair]) -> list[Decision]:
        """One decision per pair, in the order the pairs were given."""
        decisions: list[Decision | None] = [None] * len(pairs)

        askable: list[tuple[int, Pair]] = []
        for index, pair in enumerate(pairs):
            # Nothing to offer, so nothing to ask; counted apart as different facts.
            if is_self_pair(pair):
                self.self_loops += 1
                decisions[index] = Decision("", "", NONE_RELATION, "")
            elif not offered_options(pair):
                self.no_legal_relation += 1
                decisions[index] = Decision("", "", NONE_RELATION, "")
            else:
                askable.append((index, pair))

        batches = [
            askable[start : start + self.batch_size]
            for start in range(0, len(askable), self.batch_size)
        ]
        results = await asyncio.gather(
            *(self._classify_batch([pair for _, pair in batch]) for batch in batches),
            return_exceptions=True,
        )

        for batch, result in zip(batches, results, strict=True):
            if isinstance(result, BaseException):
                # The task itself died; charge every pair in it.
                logger.warning("classification task failed: %s", result)
                self.call_failures += len(batch)
                result = [Decision("", "", NO_ANSWER, "")] * len(batch)
            for (index, _), decision in zip(batch, result, strict=True):
                decisions[index] = decision

        # Guards a programming error: a gap would silently misalign every later
        # decision with a different edge.
        if any(decision is None for decision in decisions):
            raise RuntimeError("a pair was left undecided: batch/pair alignment is broken")
        return [decision for decision in decisions if decision is not None]

    async def _classify_batch(self, batch: list[Pair]) -> list[Decision]:
        try:
            async with self._semaphore:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": render_prompt(batch)}],
                    response_format={"type": "json_object"},
                    temperature=self.temperature,
                    seed=self.seed,
                )
            self.calls += 1
            usage = getattr(response, "usage", None)
            self.input_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
            self.output_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
            payload = json.loads(response.choices[0].message.content or "{}")
        except Exception as exc:  # one batch must not abort a chapter
            logger.warning("classification failed for %d pairs: %s", len(batch), exc)
            self.call_failures += len(batch)
            return [Decision("", "", NO_ANSWER, "")] * len(batch)

        return self._parse(payload, batch)

    def _parse(self, payload: dict, batch: list[Pair]) -> list[Decision]:
        """Answers keyed by their number, so one bad item cannot shift the rest."""
        by_number: dict[int, dict] = {}
        raw = payload.get("answers")
        for answer in raw if isinstance(raw, list) else []:
            if not isinstance(answer, dict):
                continue
            try:
                number = int(answer.get("n"))
            except (TypeError, ValueError):
                continue
            # First answer for a number wins; a duplicate is not a second vote.
            by_number.setdefault(number, answer)

        return [
            self._decide(by_number.get(position), pair)
            for position, pair in enumerate(batch, start=1)
        ]

    def _decide(self, answer: dict | None, pair: Pair) -> Decision:
        if answer is None:
            logger.warning("no answer for %s / %s", pair.a_name, pair.b_name)
            self.unanswered += 1
            return Decision("", "", NO_ANSWER, "")

        chosen = _fold_option(str(answer.get("answer", "") or ""))
        confidence = str(answer.get("confidence", "") or "").strip().lower()
        if not chosen:
            logger.warning("empty answer for %s / %s", pair.a_name, pair.b_name)
            self.unanswered += 1
            return Decision("", "", NO_ANSWER, "")
        if chosen == NONE_RELATION.casefold():
            return Decision("", "", NONE_RELATION, confidence)

        # Exact match against this item's offers; anything else is never a decline.
        for option_source, option_target, option_rel in offered_options(pair):
            if _fold_option(render_option(option_source, option_target, option_rel)) == chosen:
                return Decision(option_source, option_target, option_rel.value, confidence)

        logger.warning(
            "answer %r for %s / %s names no offered option",
            answer.get("answer"), pair.a_name, pair.b_name,
        )
        self.off_vocabulary += 1
        return Decision("", "", NO_ANSWER, "")
