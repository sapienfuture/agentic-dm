"""Local reranking, in one place: the model, the floor, the reordering.

Free and on this machine: the cross-encoder named in settings runs on CPU through fastembed
(ONNX), its files cached beside the embedding model. It only REORDERS and FILTERS candidate
sections; the answer is still a verbatim slice of section text (`passage.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from functools import lru_cache
from typing import Any, Protocol

from backend.core.config import settings


class Reranker(Protocol):
    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


class LocalReranker:
    """The configured cross-encoder, loaded on first use so a switch-off run never pays for it."""

    def __init__(self) -> None:
        self._model = None

    def _loaded(self):
        if self._model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._model = TextCrossEncoder(
                settings.local_reranker_model,
                cache_dir=str(settings.local_embedding_cache_dir),
            )
        return self._model

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        return [float(s) for s in self._loaded().rerank(query, list(documents))]


@lru_cache
def get_reranker() -> Reranker:
    return LocalReranker()


def rerank_text(passage: Any) -> str:
    """What a section is scored as: its heading, then its text."""
    return f"{passage.section}\n{passage.text}" if passage.section else passage.text


def rerank_passages[P](
    reranker: Reranker,
    question: str,
    candidates: Sequence[P],
    *,
    floor: float | None = None,
) -> list[P]:
    """Candidates best first by the reranker's score; those under `floor` are dropped.

    Ties keep the incoming order. Text and ids are untouched: only `score` is replaced.
    """
    if not candidates:
        return []
    scores = reranker.score(question, [rerank_text(p) for p in candidates])
    scored = [replace(p, score=s) for p, s in zip(candidates, scores, strict=True)]
    scored.sort(key=lambda p: -p.score)
    return [p for p in scored if floor is None or p.score >= floor]
