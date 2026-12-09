"""The local reranker: re-sorts the top passages, only when no resolved name led.

Real Neo4j (the test instance), on a small rulebook of its own. The embedder and the
reranker are stand-ins, so these tests prove the gate and the plumbing; how well the real
model ranks is measured by the rules evals (`eval_retrieval`, SRD in CI, 13th Age locally).
"""

import pytest

from backend.canon.retrieval import CanonRetriever
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.embed_sections import embed_book

pytestmark = pytest.mark.neo4j

BOOK = "pytest-rerank"
DIMS = settings.local_embedding_dimensions

#: Words that mean the same thing share a direction; everything else is zero.
CONCEPTS = [
    {"blind", "blinded", "sight", "seeing", "see", "vision", "dark"},
    {"grapple", "grappled", "held", "seized", "grip", "grabbed", "escape"},
    {"rest", "sleep", "slumber", "night", "camp", "recover"},
]

SECTIONS = {
    f"{BOOK}:rules#0": ("Zzblind", "A creature that cannot see has no sight at all in the dark."),
    f"{BOOK}:rules#1": ("Zzhold", "Held by a grip, a creature's speed becomes 0 until escape."),
    f"{BOOK}:rules#2": ("Zzrest", "A long camp at night lets a body recover, even in the dark."),
}

#: Shares meaning with all three sections, and names none of them.
QUESTION = "in the dark at night, held in a grip, can I see or recover"


class FakeEmbedder:
    def _vector(self, text):
        words = {w.strip(".,?'\"").lower() for w in text.split()}
        vector = [0.0] * DIMS
        for slot, group in enumerate(CONCEPTS):
            vector[slot] = float(len(words & group))
        if not any(vector):
            vector[DIMS - 1] = 1.0
        return vector

    def embed_documents(self, texts):
        return [self._vector(t) for t in texts]

    def embed_query(self, text):
        return self._vector(text)


class Prefers:
    """Scores a document by whether it holds `word`, and records what it was shown."""

    def __init__(self, word):
        self.word = word
        self.seen: list[tuple[str, list[str]]] = []

    def score(self, query, documents):
        self.seen.append((query, list(documents)))
        return [1.0 if self.word in d else 0.0 for d in documents]


class ExplodingReranker:
    def score(self, query, documents):
        raise AssertionError("the reranker must not run")


class BrokenReranker:
    def score(self, query, documents):
        raise OSError("model files missing")


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": BOOK}).consume()
    session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": BOOK}).consume()


@pytest.fixture
def book():
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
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


@pytest.fixture
def embedded(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    return book


def _retriever(**kw):
    kw.setdefault("embeddings", True)
    kw.setdefault("embedder", FakeEmbedder())
    return CanonRetriever(book=BOOK, **kw)


def _ids(result):
    return [p.section_id for p in result.passages]


def _name_zzhold(session):
    session.run(
        "MATCH (s:Section {id:$s}) "
        "CREATE (e:Entity:RULE {id:$e, name:'Zzhold', plane:'canon', status:'accepted'}) "
        "CREATE (m:Mention {id:$m, plane:'canon', occurrences:1, offsets:[0], "
        "display_name:'Zzhold', scanned:true}) "
        "CREATE (m)-[:REFERS_TO]->(e) CREATE (m)-[:IN_SECTION]->(s) "
        "CREATE (s)-[:DESCRIBES]->(e)",
        {"s": f"{BOOK}:rules#1", "e": f"{BOOK}:zzhold", "m": f"{BOOK}:m"}).consume()
    session.run(
        "MATCH (e:Entity {id:$e}) "
        "MERGE (a:Alias {normalized:'zzhold'}) SET a.name='Zzhold', a.id=$a "
        "MERGE (a)-[:ALIAS_OF]->(e)", {"e": f"{BOOK}:zzhold", "a": f"{BOOK}:a"}).consume()


def test_an_unnamed_question_is_led_by_what_the_reranker_scores_highest(embedded):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert len(plain.passages) >= 2
    last = plain.passages[-1]
    favourite = SECTIONS[last.section_id][0]
    result = _retriever(rerank=True, reranker=Prefers(favourite)).retrieve(QUESTION)
    assert result.passages[0].section_id == last.section_id
    assert sorted(_ids(result)) == sorted(_ids(plain))


def test_the_reranker_reads_each_heading_and_the_start_of_its_text(embedded, monkeypatch):
    monkeypatch.setattr(settings, "rerank_chars", 12)
    judge = Prefers("Zzrest")
    result = _retriever(rerank=True, reranker=judge).retrieve(QUESTION)
    (query, documents), = judge.seen
    assert query == QUESTION
    shown = [
        f"{SECTIONS[sid][0]}\n{SECTIONS[sid][1][:12]}"
        for sid in _ids(result)
    ]
    assert sorted(documents) == sorted(shown)


def test_only_the_top_rerank_depth_passages_move(embedded, monkeypatch):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert len(plain.passages) == 3
    monkeypatch.setattr(settings, "rerank_depth", 2)
    second = SECTIONS[plain.passages[1].section_id][0]
    judge = Prefers(second)
    result = _retriever(rerank=True, reranker=judge).retrieve(QUESTION)
    assert len(judge.seen[0][1]) == 2
    assert _ids(result) == [_ids(plain)[1], _ids(plain)[0], _ids(plain)[2]]


def test_a_reordered_passage_is_still_the_section_text_verbatim(embedded):
    result = _retriever(rerank=True, reranker=Prefers("Zzrest")).retrieve(QUESTION)
    for passage in result.passages:
        assert passage.text == SECTIONS[passage.section_id][1]


def test_a_question_led_by_a_resolved_name_keeps_its_order(embedded):
    _name_zzhold(embedded)
    plain = _retriever(rerank=False).retrieve("What is Zzhold?")
    assert plain.passages[0].section_id == f"{BOOK}:rules#1"
    result = _retriever(rerank=True, reranker=ExplodingReranker()).retrieve("What is Zzhold?")
    assert result == plain


def test_switch_off_never_wakes_the_reranker(embedded):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert _retriever(rerank=False, reranker=ExplodingReranker()).retrieve(QUESTION) == plain


def test_the_settings_switch_decides_when_the_retriever_does_not(embedded, monkeypatch):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    monkeypatch.setattr(settings, "rerank_enabled", False)
    assert _retriever(reranker=ExplodingReranker()).retrieve(QUESTION) == plain


def test_words_only_never_wakes_the_reranker(embedded):
    plain = _retriever(embeddings=False, rerank=False).retrieve(QUESTION)
    result = _retriever(embeddings=False, rerank=True,
                        reranker=ExplodingReranker()).retrieve(QUESTION)
    assert result == plain


def test_a_book_never_embedded_never_wakes_the_reranker(book):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert _retriever(rerank=True, reranker=ExplodingReranker()).retrieve(QUESTION) == plain


def test_a_failing_reranker_keeps_the_order(embedded):
    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert _retriever(rerank=True, reranker=BrokenReranker()).retrieve(QUESTION) == plain
