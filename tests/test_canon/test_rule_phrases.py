"""Players' phrases reach the rule they mean as search words, never as a name anchor.

Real Neo4j (the test instance), a small rulebook of its own. The phrase table is graph
data on the book (written at load time by the game system's loader), so `canon` never
imports `system`.
"""

import json

import pytest

from backend.canon.questions import phrase_terms
from backend.canon.retrieval import CanonRetriever
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.apply_schema import rebuild_stale_text_index

BOOK = "pytest-phrases"
TABLE = {"zzthirst": ["run out of water", "no water"], "zzcalm": ["talk into"]}


def test_a_phrase_matches_when_all_its_words_are_in_the_question_in_any_order():
    assert phrase_terms("what if the party runs out of water?", TABLE) == ["zzthirst"]
    assert phrase_terms("we have no water left", TABLE) == ["zzthirst"]
    assert phrase_terms("can I talk a guard into it", TABLE) == ["zzcalm"]


def test_a_question_with_no_phrase_adds_nothing():
    assert phrase_terms("what is a fireball", TABLE) == []
    assert phrase_terms("out of ideas", TABLE) == []
    assert phrase_terms("anything", {}) == []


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
            "CREATE (b:Book {slug:$p, id:$p, plane:'canon', reference:true, "
            "rule_phrases:$table}) "
            "CREATE (c:Chapter {id:'pytest-phrases:rules', slug:'pytest-phrases:rules', "
            "title:'Rules', index:0, plane:'canon'}) CREATE (b)-[:HAS_CHAPTER]->(c) "
            "CREATE (s:Section {id:'pytest-phrases:rules#0', heading:'Zzthirst', "
            "text:'A body without a drink weakens.', plane:'canon', index:0}) "
            "CREATE (c)-[:HAS_SECTION]->(s)",
            {"p": BOOK, "table": json.dumps(TABLE)}).consume()
        yield session
        _wipe(session)


QUESTION = "what happens if we run out of water"


def test_a_phrase_finds_the_rule_the_players_words_never_name(book):
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve(QUESTION)
    assert "pytest-phrases:rules#0" in result.section_ids
    assert "zzthirst" in result.terms


def test_without_a_table_on_the_book_the_same_question_finds_nothing(book):
    book.run("MATCH (b:Book {slug:$p}) REMOVE b.rule_phrases", {"p": BOOK}).consume()
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve(QUESTION)
    assert result.section_ids == ()


def test_a_phrase_never_becomes_a_name_anchor(book):
    result = CanonRetriever(book=BOOK, embeddings=False).retrieve(QUESTION)
    assert result.anchors == ()
    assert result.path == "text"


def test_the_rule_term_joins_the_meaning_query(book):
    seen = []

    class Recorder:
        def embed_query(self, text):
            seen.append(text)
            return [0.0] * 384

    book.run("MATCH (b:Book {slug:$p}) SET b.embedded = true", {"p": BOOK}).consume()
    CanonRetriever(book=BOOK, embedder=Recorder()).retrieve(QUESTION)
    assert seen and QUESTION in seen[0] and "zzthirst" in seen[0]
