"""Word search and embedding search side by side, on a small rulebook of its own.

Real Neo4j (the test instance). The embedder is a stand-in with a tiny vocabulary of
related words, so these tests prove the plumbing: the index, the loader step, the
merge, the switch. How well the real model ranks is measured on the real PDF
(`test_srd52_embeddings.py`) and by the rules eval.
"""

import pytest

from backend.canon.embeddings import section_embedding_text
from backend.canon.retrieval import PATH_FUSED, PATH_TEXT, CanonRetriever
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts import apply_schema
from backend.scripts.apply_schema import rebuild_stale_text_index
from backend.scripts.embed_sections import embed_book

pytestmark = pytest.mark.neo4j

BOOK = "pytest-fuse"
DIMS = settings.local_embedding_dimensions

#: Words that mean the same thing share a direction; everything else is zero.
CONCEPTS = [
    {"blind", "blinded", "sight", "seeing", "see", "vision", "dark"},
    {"grapple", "grappled", "held", "seized", "grip", "grabbed", "escape"},
    {"rest", "sleep", "slumber", "night", "camp", "recover"},
]

SECTIONS = {
    "pytest-fuse:rules#0": ("Zzblind", "A creature that cannot see has no sight at all."),
    "pytest-fuse:rules#1": ("Zzhold", "Held by a grip, a creature's speed becomes 0."),
    "pytest-fuse:rules#2": ("Zzrest", "A long camp at night lets a body recover."),
    "pytest-fuse:rules#3": ("Zzresistance", "Damage of a kind is halved."),
}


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


class ExplodingEmbedder:
    def embed_documents(self, texts):
        raise AssertionError("the model must not run")

    embed_query = embed_documents


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n", {"p": BOOK}).consume()
    session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": BOOK}).consume()


@pytest.fixture
def book():
    with neo4j_session() as session:
        rebuild_stale_text_index(session)
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
        _wipe(session)
        session.run(
            "CREATE (b:Book {slug:$p, id:$p, plane:'canon', reference:true}) "
            "CREATE (c:Chapter {id:'pytest-fuse:rules', slug:'pytest-fuse:rules', "
            "title:'Rules', index:0, plane:'canon'}) "
            "CREATE (b)-[:HAS_CHAPTER]->(c)", {"p": BOOK}).consume()
        for index, (section_id, (heading, text)) in enumerate(SECTIONS.items()):
            session.run(
                "MATCH (c:Chapter {id:'pytest-fuse:rules'}) "
                "CREATE (s:Section {id:$id, heading:$h, text:$t, plane:'canon', index:$i}) "
                "CREATE (c)-[:HAS_SECTION]->(s)",
                {"id": section_id, "h": heading, "t": text, "i": index}).consume()
        yield session
        _wipe(session)


#: Shares no word with the Zzblind section, so only meaning can find it.
LOOSE_QUESTION = "what happens when my vision fails"


def test_the_vector_index_exists_and_is_online(book):
    rows = book.run(
        "SHOW INDEXES YIELD name, type, state WHERE name = 'section_embedding' "
        "RETURN type, state").data()
    assert rows == [{"type": "VECTOR", "state": "ONLINE"}]


def test_embedding_a_book_stores_a_vector_per_section_and_marks_the_book(book):
    count = embed_book(BOOK, embedder=FakeEmbedder())
    assert count == len(SECTIONS)
    sizes = book.run(
        "MATCH (:Book {slug:$p})-[:HAS_CHAPTER]->()-[:HAS_SECTION]->(s) "
        "RETURN size(s.embedding) AS n", {"p": BOOK}).data()
    assert {r["n"] for r in sizes} == {DIMS}
    assert book.run("MATCH (b:Book {slug:$p}) RETURN b.embedded AS e",
                    {"p": BOOK}).single()["e"] is True


def test_embedding_twice_embeds_nothing_the_second_time(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    assert embed_book(BOOK, embedder=FakeEmbedder()) == 0


def test_the_text_embedded_is_the_heading_and_the_text(book):
    seen = []

    class Recorder(FakeEmbedder):
        def embed_documents(self, texts):
            seen.extend(texts)
            return super().embed_documents(texts)

    embed_book(BOOK, embedder=Recorder())
    heading, text = SECTIONS["pytest-fuse:rules#0"]
    assert section_embedding_text(heading, text) in seen


def test_words_alone_miss_a_question_that_shares_no_words(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve(LOOSE_QUESTION)
    assert "pytest-fuse:rules#0" not in [p.section_id for p in result.passages]


def test_with_embeddings_on_the_section_that_means_it_is_found_first(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    result = CanonRetriever(book=BOOK, embeddings=True, embedder=FakeEmbedder()
                            ).retrieve(LOOSE_QUESTION)
    assert result.passages[0].section_id == "pytest-fuse:rules#0"
    assert result.path == PATH_FUSED
    assert result.passages[0].path == PATH_FUSED


def test_a_quoted_passage_is_still_the_section_text_verbatim(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    result = CanonRetriever(book=BOOK, embeddings=True, embedder=FakeEmbedder()
                            ).retrieve(LOOSE_QUESTION)
    for passage in result.passages:
        assert passage.text == SECTIONS[passage.section_id][1]


def test_switch_off_gives_what_word_search_alone_gives(book):
    question = "what does a creature that cannot see have"
    before = CanonRetriever(book=BOOK, embeddings=False).retrieve(question)
    embed_book(BOOK, embedder=FakeEmbedder())
    after = CanonRetriever(book=BOOK, embeddings=False,
                           embedder=ExplodingEmbedder()).retrieve(question)
    assert after == before
    assert after.path == PATH_TEXT


def test_a_book_never_embedded_never_wakes_the_model(book):
    question = "what does a creature that cannot see have"
    plain = CanonRetriever(book=BOOK, embeddings=False).retrieve(question)
    result = CanonRetriever(book=BOOK, embeddings=True,
                            embedder=ExplodingEmbedder()).retrieve(question)
    assert result == plain


def test_a_question_that_names_a_rule_never_reaches_the_embedding_step(book):
    embed_book(BOOK, embedder=FakeEmbedder())
    book.run(
        "MATCH (s:Section {id:'pytest-fuse:rules#1'}) "
        "CREATE (e:Entity:RULE {id:'pytest-fuse:zzhold', name:'Zzhold', plane:'canon', "
        "status:'accepted'}) "
        "CREATE (m:Mention {id:'pytest-fuse:m', plane:'canon', occurrences:1, offsets:[0], "
        "display_name:'Zzhold', scanned:true}) "
        "CREATE (m)-[:REFERS_TO]->(e) CREATE (m)-[:IN_SECTION]->(s) "
        "CREATE (s)-[:DESCRIBES]->(e)").consume()
    book.run("CALL { MATCH (e:Entity {id:'pytest-fuse:zzhold'}) RETURN e } "
             "MERGE (a:Alias {normalized:'zzhold'}) SET a.name='Zzhold', a.id='pytest-fuse:a' "
             "MERGE (a)-[:ALIAS_OF]->(e)").consume()
    result = CanonRetriever(book=BOOK, embeddings=True, embedder=ExplodingEmbedder()
                            ).retrieve("What is Zzhold?")
    assert result.path == "graph"
    assert result.passages[0].section_id.endswith("pytest-fuse:rules#1")


def test_a_failing_model_falls_back_to_word_search(book):
    question = "what does a creature that cannot see have"
    plain = CanonRetriever(book=BOOK, embeddings=False).retrieve(question)
    embed_book(BOOK, embedder=FakeEmbedder())

    class Broken(FakeEmbedder):
        def embed_query(self, text):
            raise OSError("model files missing")

    result = CanonRetriever(book=BOOK, embeddings=True, embedder=Broken()).retrieve(question)
    assert result == plain


def test_the_retrieval_session_logs_no_neo4j_notifications(book, caplog):
    """A books-only graph has no campaign fields, so the queries that name them warn.

    That is not news to a reader of the rules, so the retrieval session asks for none,
    and the lookup still returns.
    """
    import logging

    retriever = CanonRetriever(book=BOOK, embeddings=False)
    with caplog.at_level(logging.DEBUG, logger="neo4j.notifications"):
        with retriever._session() as session:
            session.run("MATCH (s:Section) RETURN s.no_such_field AS x LIMIT 1").consume()
        result = retriever.retrieve("what does Zzblind do")
    assert result.found
    noise = [r.getMessage() for r in caplog.records if r.name == "neo4j.notifications"]
    assert noise == []


def test_a_heading_is_found_by_another_form_of_its_word(book):
    """Stemming: "resistant" finds the section headed "Zzresistance"."""
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve("am I zzresistant")
    assert "pytest-fuse:rules#3" in result.section_ids


def test_apply_schema_rebuilds_a_text_index_made_with_the_wrong_analyzer(book):
    book.run("DROP INDEX section_text IF EXISTS").consume()
    book.run("CREATE FULLTEXT INDEX section_text FOR (s:Section) "
             "ON EACH [s.heading, s.text]").consume()
    assert apply_schema.main() == 0
    analyzer = book.run(
        "SHOW FULLTEXT INDEXES YIELD name, options WHERE name = 'section_text' "
        "RETURN options.indexConfig['fulltext.analyzer'] AS analyzer").single()["analyzer"]
    assert analyzer == "english"
    assert rebuild_stale_text_index(book) is False


class FarEmbedder(FakeEmbedder):
    """Puts every question in a direction no section uses, so meaning finds nothing near."""

    def embed_query(self, text):
        vector = [0.0] * DIMS
        vector[DIMS - 2] = 1.0
        return vector


def _cutoffs(monkeypatch, meaning, words):
    from backend.canon import retrieval

    monkeypatch.setattr(retrieval, "MEANING_CUTOFF", meaning)
    monkeypatch.setattr(retrieval, "WORDS_CUTOFF", words)


def test_a_question_far_from_every_section_by_meaning_and_words_comes_back_empty(
        book, monkeypatch):
    embed_book(BOOK, embedder=FakeEmbedder())
    _cutoffs(monkeypatch, meaning=0.9, words=99.0)
    result = CanonRetriever(book=BOOK, embedder=FarEmbedder()).retrieve(
        "what about the zork gizmo")
    assert result.passages == ()
    assert "not in" in result.miss_reason and "books" in result.miss_reason
    assert result.top_meaning is not None and result.top_meaning < 0.9


def test_a_close_meaning_or_a_strong_word_match_keeps_its_answer(book, monkeypatch):
    embed_book(BOOK, embedder=FakeEmbedder())
    _cutoffs(monkeypatch, meaning=0.9, words=99.0)
    near = CanonRetriever(book=BOOK, embedder=FakeEmbedder()).retrieve(LOOSE_QUESTION)
    assert near.found
    _cutoffs(monkeypatch, meaning=0.9, words=0.0)
    word_only = CanonRetriever(book=BOOK, embedder=FarEmbedder()).retrieve("is it zzhold")
    assert word_only.found


def test_the_cutoff_never_applies_without_meaning_scores(book, monkeypatch):
    """With embeddings off there is no cosine to read, so the words alone never empty it."""
    _cutoffs(monkeypatch, meaning=0.9, words=99.0)
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve("is it zzhold")
    assert result.found
