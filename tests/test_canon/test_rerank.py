"""The local reranker: it only reorders and filters, and only on a reference rulebook.

The reranker here is a stand-in that scores by shared words, so these prove the plumbing:
the switch, the floor, the name rule, the fallback. How well the real model ranks is
measured by the rules eval (`eval_retrieval --rerank on`).
"""

import pytest

from backend.canon.rerank import rerank_passages
from backend.canon.retrieval import PATH_FUSED, CanonRetriever, Passage
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.embed_sections import embed_book
from tests.test_canon.test_fused_retrieval import CONCEPTS, DIMS  # noqa: F401


def _passage(section_id, text, heading="H"):
    return Passage(
        section_id=section_id, chapter="c", chapter_index=0, section=heading,
        section_index=0, text=text, occurrences=0, entity_ids=(),
    )


class WordReranker:
    """Scores a document by how many of the query's words it holds."""

    def __init__(self):
        self.calls = []

    def score(self, query, documents):
        self.calls.append((query, list(documents)))
        words = {w.strip(".,?'\"").lower() for w in query.split()}
        return [float(len(words & {w.strip(".,?'\"").lower() for w in d.split()}))
                for d in documents]


class ExplodingReranker:
    def score(self, query, documents):
        raise AssertionError("the model must not run")


def test_candidates_come_back_best_first_with_their_text_untouched():
    a = _passage("a", "nothing shared here")
    b = _passage("b", "blinded creatures cannot see")
    out = rerank_passages(WordReranker(), "can a blinded creature see", [a, b])
    assert [p.section_id for p in out] == ["b", "a"]
    assert [p.text for p in out] == ["blinded creatures cannot see", "nothing shared here"]


def test_ties_keep_the_incoming_order():
    a, b = _passage("a", "same"), _passage("b", "same")
    out = rerank_passages(WordReranker(), "same", [a, b])
    assert [p.section_id for p in out] == ["a", "b"]


def test_a_candidate_under_the_floor_is_dropped():
    a = _passage("a", "nothing shared")
    b = _passage("b", "blinded creature")
    out = rerank_passages(WordReranker(), "blinded creature", [a, b], floor=1.0)
    assert [p.section_id for p in out] == ["b"]


def test_no_candidates_never_wakes_the_model():
    assert rerank_passages(ExplodingReranker(), "q", []) == []


def test_the_heading_is_scored_with_the_text():
    reranker = WordReranker()
    rerank_passages(reranker, "q", [_passage("a", "body", heading="Title")])
    assert reranker.calls[0][1] == ["Title\nbody"]


# -- on a book, against the real test graph -------------------------------------------

pytestmark = pytest.mark.neo4j

BOOK = "pytest-rerank"
SECTIONS = {
    "pytest-rerank:rules#0": ("Zzblind", "A creature that cannot see has no sight at all."),
    "pytest-rerank:rules#1": ("Zzhold", "Held by a grip, a creature's speed becomes 0."),
    "pytest-rerank:rules#2": ("Zzrest", "A long camp at night lets a body recover."),
}
QUESTION = "what happens to a creature that cannot see"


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


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": BOOK}).consume()
    session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": BOOK}).consume()


def _make_book(reference):
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
        _wipe(session)
        session.run(
            "CREATE (b:Book {slug:$p, id:$p, plane:'canon', reference:$ref}) "
            "CREATE (c:Chapter {id:'pytest-rerank:rules', slug:'pytest-rerank:rules', "
            "title:'Rules', index:0, plane:'canon'}) "
            "CREATE (b)-[:HAS_CHAPTER]->(c)", {"p": BOOK, "ref": reference}).consume()
        for index, (section_id, (heading, text)) in enumerate(SECTIONS.items()):
            session.run(
                "MATCH (c:Chapter {id:'pytest-rerank:rules'}) "
                "CREATE (s:Section {id:$id, heading:$h, text:$t, plane:'canon', index:$i}) "
                "CREATE (c)-[:HAS_SECTION]->(s)",
                {"id": section_id, "h": heading, "t": text, "i": index}).consume()
    embed_book(BOOK, embedder=FakeEmbedder())


@pytest.fixture
def rulebook():
    _make_book(True)
    yield
    with neo4j_session() as session:
        _wipe(session)


@pytest.fixture
def adventure():
    _make_book(False)
    yield
    with neo4j_session() as session:
        _wipe(session)


def _retriever(**kwargs):
    kwargs.setdefault("embedder", FakeEmbedder())
    return CanonRetriever(book=BOOK, embeddings=True, **kwargs)


@pytest.mark.usefixtures("rulebook")
def test_the_reranker_puts_the_section_it_scores_highest_first():
    plain = _retriever(rerank=False).retrieve(QUESTION)
    reranker = WordReranker()
    result = _retriever(rerank=True, reranker=reranker).retrieve(QUESTION)
    assert result.passages[0].section_id == "pytest-rerank:rules#0"
    assert result.passages[0].path == PATH_FUSED
    assert reranker.calls, "the reranker was never asked"
    assert {p.section_id for p in result.passages} <= {p.section_id for p in plain.passages}


@pytest.mark.usefixtures("rulebook")
def test_a_quoted_passage_is_still_the_section_text_verbatim():
    result = _retriever(rerank=True, reranker=WordReranker()).retrieve(QUESTION)
    assert result.passages
    for passage in result.passages:
        assert passage.text == SECTIONS[passage.section_id][1]


@pytest.mark.usefixtures("rulebook")
def test_switch_off_gives_the_search_order_and_never_wakes_the_model(monkeypatch):
    off = _retriever(rerank=False, reranker=ExplodingReranker()).retrieve(QUESTION)
    monkeypatch.setattr(settings, "reranker_enabled", False)
    default = _retriever(reranker=ExplodingReranker()).retrieve(QUESTION)
    assert off == default


@pytest.mark.usefixtures("adventure")
def test_an_adventure_is_never_reranked():
    plain = _retriever(rerank=False).retrieve(QUESTION)
    result = _retriever(rerank=True, reranker=ExplodingReranker()).retrieve(QUESTION)
    assert result == plain


@pytest.mark.usefixtures("rulebook")
def test_a_failing_model_falls_back_to_the_search_order():
    class Broken:
        def score(self, query, documents):
            raise OSError("model files missing")

    plain = _retriever(rerank=False).retrieve(QUESTION)
    assert _retriever(rerank=True, reranker=Broken()).retrieve(QUESTION) == plain


@pytest.mark.usefixtures("rulebook")
def test_a_question_nothing_scores_well_for_returns_nothing(monkeypatch):
    monkeypatch.setattr(settings, "reranker_floor", 99.0)
    result = _retriever(rerank=True, reranker=WordReranker()).retrieve(QUESTION)
    assert result.passages == ()
    assert result.miss_reason


@pytest.mark.usefixtures("rulebook")
def test_the_pool_size_comes_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "reranker_pool", 1)
    reranker = WordReranker()
    _retriever(rerank=True, reranker=reranker).retrieve(QUESTION)
    assert all(len(docs) <= 1 for _, docs in reranker.calls)
