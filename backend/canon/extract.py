"""Extract candidate entities and relationships, one layer at a time.

Focused per-layer passes give cleaner output and fail diagnosably. Candidates are
keyed by NAME; minting ids and cross-chapter dedup are stage 2b's job.
"""

import asyncio
import json
import logging

from openai import AsyncOpenAI

from backend.canon.models import CandidateEdge, CandidateNode, ExtractionUnit
from backend.core.config import settings
from backend.graph.schema import (
    CANON_ENTITY_TYPES,
    LAYER_MAP,
    RELATIONSHIP_GLOSS,
    Layer,
    RelationshipType,
)

logger = logging.getLogger(__name__)

EXTRACTION_MODEL = "gpt-4o-mini"

# Fixed to remove temperature-driven recall swing. It does NOT make edge sets
# stable (runs still churn ~half their edges); stage 2b should use consensus.
EXTRACTION_SEED = 20260806

_LAYER_GUIDANCE = {
    Layer.SPATIAL: (
        "Physical arrangement only: what contains what, what connects to what, "
        "and where a character or object is located."
    ),
    Layer.SOCIAL: (
        "Relationships between people and factions: who knows, serves, guards, "
        "owns, allies with, or is hostile to whom."
    ),
    Layer.NARRATIVE: (
        "Plot machinery: what an agent WANTS (SEEKS, with the reason in "
        "`evidence`), what it works against (OPPOSES), hidden identities "
        "(IDENTITY_OF), quest structure, and standing threats."
    ),
}

# Quests are never named as nouns in the prose, so the model must coin the name:
# the highest fabrication risk here. Narrative-only, and paired with `anchor_quests`.
_NARRATIVE_EXTRA = """
Emit a QUEST node when a section describes a task the party is asked to undertake
or an objective the adventure sets. Name it as a short imperative verb phrase
("Escort Ireena to Vallaki", "Free Doru from the undercroft"). Link every QUEST
you emit with GAVE_QUEST from whoever asks it, and/or OBJECTIVE_AT to where it
is pursued.

Worked contrast -- these two are easy to invert:
"Ireena carries the soul of Tatyana" is IDENTITY_OF (one being, two lives).
"Doru is Donavich's son" is RELATED_TO (two beings, one family).
"""


def layer_vocabulary(layer: Layer) -> list[str]:
    """The relationship types belonging to a layer, derived from LAYER_MAP so none is missed."""
    return sorted(r.value for r, mapped in LAYER_MAP.items() if mapped is layer)


def _prompt(unit: ExtractionUnit, layer: Layer) -> str:
    vocab = layer_vocabulary(layer)
    glosses = "\n".join(
        f"- {RELATIONSHIP_GLOSS[RelationshipType(v)]}" for v in vocab
    )
    entity_types = sorted(t.value for t in CANON_ENTITY_TYPES)
    extra = _NARRATIVE_EXTRA if layer is Layer.NARRATIVE else ""
    return f"""\
Extract {layer.value}-layer canon from this passage of a D&D sourcebook.

{_LAYER_GUIDANCE[layer]}

Use ONLY these relationship types:
{glosses}

Use ONLY these entity types: {", ".join(entity_types)}
{extra}
Rules:
- Extract only what the passage states. Do not infer from outside knowledge.
- Name entities as the passage names them. Do not invent ids.
- An entity worth extracting is one another passage could refer to. Skip scenery.
- If the passage states nothing for this layer, return empty lists. That is a
  valid and common answer.

Return JSON:
{{"nodes": [{{"name": ..., "entity_type": ..., "description": ...}}],
  "edges": [{{"source_name": ..., "target_name": ..., "rel_type": ..., "evidence": ...}}]}}

Chapter: {unit.chapter_title}
Section: {unit.heading}

---
{unit.markdown}
"""


class CandidateExtractor:
    """Runs the per-layer passes. Never raises: a bad unit yields nothing."""

    def __init__(
        self,
        client: AsyncOpenAI | None = None,
        model: str | None = None,
        concurrency: int = 6,
        temperature: float = 0.0,
        seed: int = EXTRACTION_SEED,
        max_retries: int = 6,
    ):
        # `max_retries` raised from the SDK default of 2: an exhausted retry
        # fails the sample, and one failure can discard a whole paid chapter.
        self.client = client or AsyncOpenAI(
            api_key=settings.openai_api_key, max_retries=max_retries
        )
        self.model = model or EXTRACTION_MODEL
        self.temperature = temperature
        # Consensus draws sample i with EXTRACTION_SEED + i, so samples vote on
        # reads of the passage, not on API nondeterminism.
        self.seed = seed
        self._semaphore = asyncio.Semaphore(concurrency)
        # Nodes dropped by the entity_type filter in `_parse`; surfaced by the CLI.
        self.rejected_entity_types = 0

    async def extract_unit(
        self,
        unit: ExtractionUnit,
        layer: Layer,
    ) -> tuple[list[CandidateNode], list[CandidateEdge], bool]:
        """Returns `(nodes, edges, failed)`. Never raises, always reports.

        `failed` separates an empty answer from a failed call (401, rate limit).
        """
        try:
            async with self._semaphore:
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": _prompt(unit, layer)}],
                    response_format={"type": "json_object"},
                    temperature=self.temperature,
                    seed=self.seed,
                )
            payload = json.loads(response.choices[0].message.content or "{}")
        except Exception as exc:  # one unit must not abort a chapter
            logger.warning(
                "extraction failed for %s / %s: %s", unit.chapter_slug, layer.value, exc
            )
            return [], [], True

        nodes, edges = self._parse(payload, unit, layer)
        return nodes, edges, False

    async def extract_units(
        self,
        units: list[ExtractionUnit],
        layers: list[Layer] | None = None,
    ) -> tuple[list[CandidateNode], list[CandidateEdge], int]:
        """Returns `(nodes, edges, failed_count)` over all unit x layer calls.

        Without it a quiet chapter looks like one that failed to extract.
        """
        wanted = layers or list(Layer)
        results = await asyncio.gather(
            *(self.extract_unit(u, layer) for u in units for layer in wanted),
            return_exceptions=True,
        )

        nodes: list[CandidateNode] = []
        edges: list[CandidateEdge] = []
        failed = 0
        for result in results:
            if isinstance(result, BaseException):
                logger.warning("extraction task failed: %s", result)
                failed += 1
                continue
            unit_nodes, unit_edges, unit_failed = result
            nodes.extend(unit_nodes)
            edges.extend(unit_edges)
            if unit_failed:
                failed += 1
        return nodes, edges, failed

    def _parse(
        self,
        payload: dict,
        unit: ExtractionUnit,
        layer: Layer,
    ) -> tuple[list[CandidateNode], list[CandidateEdge]]:
        allowed_rel_types = set(layer_vocabulary(layer))
        allowed_entity_types = {t.value for t in CANON_ENTITY_TYPES}
        heading = unit.heading

        raw_nodes = [n for n in payload.get("nodes", []) if str(n.get("name", "")).strip()]
        nodes = [
            CandidateNode(
                name=str(n.get("name", "")).strip(),
                entity_type=str(n.get("entity_type", "")).strip(),
                description=str(n.get("description", "") or ""),
                layer=layer.value,
                chapter_slug=unit.chapter_slug,
                section_heading=heading,
                section_index=unit.section_index,
            )
            for n in raw_nodes
            # A model ignoring its offered types must not smuggle in another one.
            if str(n.get("entity_type", "")).strip() in allowed_entity_types
        ]
        self.rejected_entity_types += len(raw_nodes) - len(nodes)

        edges = [
            CandidateEdge(
                source_name=str(e.get("source_name", "")).strip(),
                target_name=str(e.get("target_name", "")).strip(),
                rel_type=str(e.get("rel_type", "")).strip(),
                evidence=str(e.get("evidence", "") or ""),
                layer=layer.value,
                chapter_slug=unit.chapter_slug,
                section_heading=heading,
                section_index=unit.section_index,
            )
            for e in payload.get("edges", [])
            # A model that ignores its vocabulary must not smuggle another layer in.
            if str(e.get("rel_type", "")).strip() in allowed_rel_types
            and str(e.get("source_name", "")).strip()
            and str(e.get("target_name", "")).strip()
        ]

        return nodes, edges


def merge_edges(
    llm_edges: list[CandidateEdge], derived_edges: list[CandidateEdge]
) -> list[CandidateEdge]:
    """One edge per `(source_name, target_name, rel_type)`, derived one preferred.

    The derived edge wins: exact section index and cannot be hallucinated.
    """
    by_key: dict[tuple[str, str, str], CandidateEdge] = {}
    for e in llm_edges:
        by_key.setdefault((e.source_name, e.target_name, e.rel_type), e)
    for e in derived_edges:
        by_key[(e.source_name, e.target_name, e.rel_type)] = e
    return list(by_key.values())


ANCHORING_TYPES = frozenset({"GAVE_QUEST", "OBJECTIVE_AT", "SEEKS", "COMPLETED", "RESOLVES_TO"})


def anchor_quests(
    nodes: list[CandidateNode], edges: list[CandidateEdge]
) -> tuple[list[CandidateNode], list[CandidateEdge], int, int]:
    """Drop QUEST nodes no INDEPENDENT extracted entity points at, and their edges.

    The witness must come from a pass that did not also produce the quest: the
    same call that coins a quest also coins its giver and the edge between them.
    Returns surviving nodes, surviving edges, QUEST nodes dropped, edges dropped.
    """

    def fold(name: str) -> str:
        return name.strip().casefold()

    # Keyed on (name, type): a QUEST sharing a LOCATION's name must not take the
    # LOCATION's edges down with it.
    quest_layers: dict[str, set[str]] = {}
    other_layers: dict[str, set[str]] = {}
    for n in nodes:
        bucket = quest_layers if n.entity_type == "QUEST" else other_layers
        bucket.setdefault(fold(n.name), set()).add(n.layer)

    anchored: set[str] = set()

    def consider(quest_name: str, witness_name: str) -> None:
        if quest_name not in quest_layers:
            return
        # Independent: found by a pass that did not also produce the quest node.
        if other_layers.get(witness_name, set()) - quest_layers[quest_name]:
            anchored.add(quest_name)

    for e in edges:
        if e.rel_type not in ANCHORING_TYPES:
            continue
        source, target = fold(e.source_name), fold(e.target_name)
        consider(source, target)
        consider(target, source)

    dropped_names = set(quest_layers) - anchored
    surviving_nodes = [
        n for n in nodes if not (n.entity_type == "QUEST" and fold(n.name) in dropped_names)
    ]
    # A name a surviving non-quest node still carries is a live entity: keep its edges.
    surviving_names = {fold(n.name) for n in surviving_nodes}
    surviving_edges = [
        e
        for e in edges
        if not any(
            fold(name) in dropped_names and fold(name) not in surviving_names
            for name in (e.source_name, e.target_name)
        )
    ]
    dropped_count = sum(
        1 for n in nodes if n.entity_type == "QUEST" and fold(n.name) in dropped_names
    )
    return surviving_nodes, surviving_edges, dropped_count, len(edges) - len(surviving_edges)
