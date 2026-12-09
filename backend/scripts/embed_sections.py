#!/usr/bin/env python3
"""Embed a rulebook's sections into the vector index.

    uv run python -m backend.scripts.embed_sections --book srd52

Idempotent: only sections with no embedding are embedded. Marks the `:Book` as embedded,
which is what lets retrieval search by meaning there; every other book is untouched.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.embeddings import (
    CachedEmbedder,
    Embedder,
    get_embedder,
    section_embedding_text,
)
from backend.core.config import settings
from backend.core.database import neo4j_session

PENDING = """
MATCH (:Book {slug:$book})-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(s:Section)
WHERE s.embedding IS NULL
RETURN s.id AS id, s.heading AS heading, s.text AS text
ORDER BY s.id
"""

STORE = """
UNWIND $rows AS row
MATCH (s:Section {id: row.id}) SET s.embedding = row.vector
"""

MARK = "MATCH (b:Book {slug:$book}) SET b.embedded = true"

BATCH = 32


def embed_book(book: str, embedder: Embedder | None = None) -> int:
    """Embed the book's sections that have no vector yet; returns how many.

    With `embedding_vector_cache_dir` set, the configured model's vectors come from and
    go to that cache first. A caller's own embedder is never cached: the cache is keyed
    by the configured model's id.
    """
    cache = None
    if embedder is None:
        embedder = get_embedder()
        if settings.embedding_vector_cache_dir:
            cache = CachedEmbedder(embedder, settings.embedding_vector_cache_dir,
                                   settings.local_embedding_model)
            embedder = cache
    with neo4j_session() as session:
        pending = session.run(PENDING, {"book": book}).data()
        for start in range(0, len(pending), BATCH):
            chunk = pending[start:start + BATCH]
            vectors = embedder.embed_documents(
                [section_embedding_text(row["heading"], row["text"] or "") for row in chunk]
            )
            rows = [{"id": row["id"], "vector": vector} for row, vector in zip(chunk, vectors)]
            session.run(STORE, {"rows": rows}).consume()
        session.run(MARK, {"book": book}).consume()
    if cache is not None:
        cache.save()
        print(f"vector cache: {cache.hits} reused, {cache.misses} embedded")
    return len(pending)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", required=True, help="the book's slug, e.g. srd52")
    args = parser.parse_args()
    print(f"embedded {embed_book(args.book)} sections of {args.book}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
