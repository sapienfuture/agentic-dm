"""The on-disk section vector cache that lets CI's rules eval skip re-embedding the SRD.

A vector is reused only for the same model and exactly the same embedding text, so a
changed section or a changed model misses and is embedded afresh. Queries are never
cached. The last tests run the loader step (`embed_book`) on a small book in the test
Neo4j with the cache switched on.
"""

import pytest

from backend.canon.embeddings import CachedEmbedder, section_embedding_text
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.scripts import embed_sections
from backend.scripts.embed_sections import embed_book

MODEL = "test/model-a"
DIMS = settings.local_embedding_dimensions


class CountingEmbedder:
    """Deterministic vectors from the text; remembers every text it was asked for."""

    def __init__(self):
        self.documents = []
        self.queries = []

    @staticmethod
    def _vector(text):
        vector = [0.0] * DIMS
        for i, ch in enumerate(text):
            vector[i % DIMS] += (ord(ch) % 17) / 16.0
        return vector

    def embed_documents(self, texts):
        self.documents.extend(texts)
        return [self._vector(t) for t in texts]

    def embed_query(self, text):
        self.queries.append(text)
        return self._vector(text)


class ExplodingEmbedder:
    def embed_documents(self, texts):
        raise AssertionError(f"the model must not run, asked for {texts!r}")

    embed_query = embed_documents


def test_a_second_run_reads_every_vector_from_disk(tmp_path):
    first = CachedEmbedder(CountingEmbedder(), tmp_path, MODEL)
    vectors = first.embed_documents(["alpha", "beta"])
    first.save()

    second = CachedEmbedder(ExplodingEmbedder(), tmp_path, MODEL)
    assert second.embed_documents(["alpha", "beta"]) == vectors
    assert second.hits == 2 and second.misses == 0


def test_a_cached_vector_is_exactly_the_model_vector(tmp_path):
    inner = CountingEmbedder()
    expected = inner.embed_documents(["the exact text"])
    cache = CachedEmbedder(CountingEmbedder(), tmp_path, MODEL)
    cache.embed_documents(["the exact text"])
    cache.save()
    again = CachedEmbedder(ExplodingEmbedder(), tmp_path, MODEL)
    assert again.embed_documents(["the exact text"]) == expected


def test_a_changed_section_text_misses_the_cache(tmp_path):
    cache = CachedEmbedder(CountingEmbedder(), tmp_path, MODEL)
    cache.embed_documents(["Grappled\nspeed 0", "Blinded\ncannot see"])
    cache.save()

    inner = CountingEmbedder()
    again = CachedEmbedder(inner, tmp_path, MODEL)
    got = again.embed_documents(["Grappled\nspeed 0", "Blinded\ncannot see anything"])
    assert inner.documents == ["Blinded\ncannot see anything"]
    assert got[1] == CountingEmbedder._vector("Blinded\ncannot see anything")
    assert again.hits == 1 and again.misses == 1


def test_a_changed_model_misses_the_cache(tmp_path):
    cache = CachedEmbedder(CountingEmbedder(), tmp_path, MODEL)
    cache.embed_documents(["alpha"])
    cache.save()

    inner = CountingEmbedder()
    CachedEmbedder(inner, tmp_path, "test/model-b").embed_documents(["alpha"])
    assert inner.documents == ["alpha"]


def test_queries_are_never_cached(tmp_path):
    inner = CountingEmbedder()
    cache = CachedEmbedder(inner, tmp_path, MODEL)
    cache.embed_query("what does grappled do")
    cache.embed_query("what does grappled do")
    assert inner.queries == ["what does grappled do"] * 2


def test_nothing_is_written_until_saved_and_a_missing_cache_is_empty(tmp_path):
    cache = CachedEmbedder(CountingEmbedder(), tmp_path / "nowhere", MODEL)
    cache.embed_documents(["alpha"])
    assert not (tmp_path / "nowhere").exists()
    cache.save()
    assert any((tmp_path / "nowhere").iterdir())


def test_a_corrupt_cache_file_is_ignored_and_rebuilt(tmp_path):
    cache = CachedEmbedder(CountingEmbedder(), tmp_path, MODEL)
    cache.embed_documents(["alpha"])
    cache.save()
    for path in tmp_path.iterdir():
        path.write_bytes(b"not a cache")
    inner = CountingEmbedder()
    again = CachedEmbedder(inner, tmp_path, MODEL)
    again.embed_documents(["alpha"])
    assert inner.documents == ["alpha"]


BOOK = "pytest-vcache"
SECTIONS = {
    f"{BOOK}:rules#0": ("Zzgrappled", "A grappled creature's speed becomes 0."),
    f"{BOOK}:rules#1": ("Zzblinded", "A blinded creature can't see."),
}


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": BOOK}).consume()
    session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": BOOK}).consume()


@pytest.fixture
def book():
    with neo4j_session() as session:
        _wipe(session)
        session.run(
            "CREATE (b:Book {slug:$p, id:$p, plane:'canon', reference:true}) "
            "CREATE (c:Chapter {id:$c, slug:$c, title:'Rules', index:0, plane:'canon'}) "
            "CREATE (b)-[:HAS_CHAPTER]->(c)", {"p": BOOK, "c": f"{BOOK}:rules"}).consume()
        for index, (section_id, (heading, text)) in enumerate(SECTIONS.items()):
            session.run(
                "MATCH (c:Chapter {id:$c}) "
                "CREATE (s:Section {id:$id, heading:$h, text:$t, plane:'canon', index:$i}) "
                "CREATE (c)-[:HAS_SECTION]->(s)",
                {"c": f"{BOOK}:rules", "id": section_id, "h": heading, "t": text,
                 "i": index}).consume()
        yield session
        _wipe(session)


def _vectors(session):
    rows = session.run(
        "MATCH (:Book {slug:$p})-[:HAS_CHAPTER]->()-[:HAS_SECTION]->(s) "
        "RETURN s.id AS id, s.embedding AS v", {"p": BOOK}).data()
    return {r["id"]: r["v"] for r in rows}


def _model(monkeypatch, embedder):
    """Stand in for the configured model, which is the only one the loader caches."""
    monkeypatch.setattr(embed_sections, "get_embedder", lambda: embedder)
    return embedder


def _forget_vectors(session):
    session.run("MATCH (s:Section) WHERE s.id STARTS WITH $p REMOVE s.embedding",
                {"p": BOOK}).consume()


@pytest.mark.neo4j
def test_the_loader_reuses_cached_vectors_on_a_fresh_database(book, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "embedding_vector_cache_dir", tmp_path)
    _model(monkeypatch, CountingEmbedder())
    assert embed_book(BOOK) == 2
    first = _vectors(book)

    # A fresh CI database: same sections, no vectors. The model must not run.
    _forget_vectors(book)
    _model(monkeypatch, ExplodingEmbedder())
    assert embed_book(BOOK) == 2
    assert _vectors(book) == first


@pytest.mark.neo4j
def test_the_loader_embeds_a_changed_section_afresh(book, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "embedding_vector_cache_dir", tmp_path)
    _model(monkeypatch, CountingEmbedder())
    embed_book(BOOK)

    _forget_vectors(book)
    book.run("MATCH (s:Section {id:$id}) SET s.text = 'A blinded creature sees nothing.'",
             {"id": f"{BOOK}:rules#1"}).consume()
    inner = _model(monkeypatch, CountingEmbedder())
    embed_book(BOOK)
    assert inner.documents == [section_embedding_text("Zzblinded",
                                                      "A blinded creature sees nothing.")]


@pytest.mark.neo4j
def test_a_callers_own_embedder_is_never_cached(book, tmp_path, monkeypatch):
    """The cache is keyed by the configured model; a stand-in's vectors must not land in it."""
    monkeypatch.setattr(settings, "embedding_vector_cache_dir", tmp_path)
    _model(monkeypatch, ExplodingEmbedder())
    inner = CountingEmbedder()
    embed_book(BOOK, embedder=inner)
    _forget_vectors(book)
    embed_book(BOOK, embedder=inner)
    assert len(inner.documents) == 4
    assert list(tmp_path.iterdir()) == []


@pytest.mark.neo4j
def test_with_no_cache_set_nothing_is_written(book, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "embedding_vector_cache_dir", None)
    monkeypatch.chdir(tmp_path)
    _model(monkeypatch, CountingEmbedder())
    embed_book(BOOK)
    assert list(tmp_path.iterdir()) == []
