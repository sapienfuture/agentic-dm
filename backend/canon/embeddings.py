"""Local text embeddings, in one place: the model, the merge rule, the text embedded.

Free and on this machine: the model named in settings runs on CPU through fastembed (ONNX)
and its files are cached under `data/models`. Nothing leaves the machine. Embeddings only
RANK sections; the answer is still a verbatim slice of section text (`passage.py`).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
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


class CachedEmbedder:
    """Section vectors kept on disk, so a fresh database needn't run the model again.

    A vector is reused only for the same model id and exactly the same embedding text
    (keyed by a sha256 of both), so a changed section or a changed model misses. Vectors
    are stored as the model returned them, so a hit is the vector a miss would make.
    Queries pass straight through. Nothing is written until `save()`; an unreadable
    file is treated as empty. CI keeps the folder in the Actions cache under data/.
    """

    def __init__(self, inner: Embedder, folder: Path, model_id: str) -> None:
        self.inner = inner
        self.model_id = model_id
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", model_id)
        self.path = Path(folder) / f"{slug}.json"
        self.hits = 0
        self.misses = 0
        self._vectors = self._read()
        self._dirty = False

    def _read(self) -> dict[str, list[float]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("model") != self.model_id:
            return {}
        vectors = data.get("vectors")
        return vectors if isinstance(vectors, dict) else {}

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model_id}\n{text}".encode()).hexdigest()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        keys = [self._key(text) for text in texts]
        missing = dict.fromkeys(k for k in keys if k not in self._vectors)
        self.hits += len(keys) - sum(1 for k in keys if k in missing)
        self.misses += sum(1 for k in keys if k in missing)
        if missing:
            todo = {k: t for k, t in zip(keys, texts) if k in missing}
            fresh = self.inner.embed_documents(list(todo.values()))
            self._vectors.update(zip(todo.keys(), fresh))
            self._dirty = True
        return [self._vectors[k] for k in keys]

    def embed_query(self, text: str) -> list[float]:
        return self.inner.embed_query(text)

    def save(self) -> None:
        if not self._dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"model": self.model_id, "vectors": self._vectors}
        self.path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        self._dirty = False


@lru_cache
def get_embedder() -> Embedder:
    return LocalEmbedder()


class Reranker(Protocol):
    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


class LocalReranker:
    """The configured cross-encoder, loaded on first use, cached beside the embedder."""

    def __init__(self) -> None:
        self._model = None

    def _loaded(self):
        if self._model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._model = TextCrossEncoder(
                settings.rerank_model,
                cache_dir=str(settings.local_embedding_cache_dir),
            )
        return self._model

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        return [float(s) for s in self._loaded().rerank(query, list(documents))]


@lru_cache
def get_reranker() -> Reranker:
    return LocalReranker()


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
