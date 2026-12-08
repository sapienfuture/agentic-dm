"""Embedding search on the real SRD 5.2.1 with the real local model (CI downloads both).

Plain-language questions that share almost no words with the rule they mean. Only headings
are asserted: no book text is stored here.
"""

from pathlib import Path

import pytest

from backend.canon.retrieval import PATH_FUSED, CanonRetriever
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.fetch_srd import fetch
from backend.scripts.load_srd import load
from backend.system.dnd5e import DOCUMENTS

pytestmark = [pytest.mark.srd52, pytest.mark.neo4j]

DOC = DOCUMENTS["srd52"]
DATA = Path(__file__).resolve().parents[2] / "data"


@pytest.fixture(scope="module")
def loaded():
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
    load(fetch(DOC, DATA), DOC, apply=True)
    yield
    with neo4j_session() as session:
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                    {"p": f"{DOC.prefix}:"}).consume()
        session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": DOC.prefix}).consume()


@pytest.mark.parametrize("question,heading", [
    ("How do I get back up after being knocked down?", "Prone [Condition]"),
    ("Can a terrified creature walk toward the thing it fears?", "Frightened [Condition]"),
])
def test_a_plain_question_finds_the_rule_it_means(loaded, question, heading):
    result = CanonRetriever(book=DOC.prefix, embeddings=True).retrieve(question)
    assert result.path == PATH_FUSED
    assert heading in [p.section for p in result.passages[:3]]


def test_every_returned_quote_is_a_slice_of_its_section(loaded):
    result = CanonRetriever(book=DOC.prefix, embeddings=True).retrieve(
        "How do I get back up after being knocked down?")
    with neo4j_session() as session:
        for passage in result.passages:
            stored = session.run("MATCH (s:Section {id:$id}) RETURN s.text AS t",
                                 {"id": passage.section_id}).single()["t"]
            assert passage.text in stored
