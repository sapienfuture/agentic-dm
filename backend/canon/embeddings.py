"""Local text embeddings, in one place: the model, the merge rule, the text embedded.

Free and on this machine: the model named in settings runs on CPU through fastembed (ONNX)
and its files are cached under `data/models`. Nothing leaves the machine. Embeddings only
RANK sections; the answer is still a verbatim slice of section text (`passage.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Protocol

from backend.core.config import settings

#: Reciprocal rank fusion's constant, as in the paper and in DMCopilot.
RRF_K = 60


class Embedder(Protocol):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class LocalEmbedder:
    """The configured model, loaded on first use so a switch-off run never pays for it."""

    def __init__(self) -> None:
        self._model = None

    def _loaded(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(
                settings.local_embedding_model,
                cache_dir=str(settings.local_embedding_cache_dir),
            )
        return self._model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._loaded().embed(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._loaded().query_embed(text))).tolist()


@lru_cache
def get_embedder() -> Embedder:
    return LocalEmbedder()


def section_embedding_text(heading: str | None, text: str) -> str:
    """What a section is embedded as: its heading, then its text."""
    return f"{heading}\n{text}" if heading else text


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], k: int = RRF_K
) -> list[tuple[str, float]]:
    """Merge rankings by summing 1/(k + rank). Ties keep the earlier ranking, then place."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(dict.fromkeys(ranking), start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])
