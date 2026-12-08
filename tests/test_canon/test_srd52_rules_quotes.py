"""Every rules passage the eval questions get back is a verbatim slice of its section.

The real SRD 5.2.1 and the real local model (CI downloads both), loaded into the test
instance. Asserts containment only: no book text is stored here.
"""

from pathlib import Path

import pytest
import yaml

from backend.canon.retrieval import DEFAULT_LIMIT, CanonRetriever
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.fetch_srd import fetch
from backend.scripts.load_srd import load
from backend.system.dnd5e import RULE_DOCUMENTS

pytestmark = [pytest.mark.srd52, pytest.mark.neo4j]

DOC = RULE_DOCUMENTS["srd52"]
ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = yaml.safe_load((ROOT / "evals" / "rules-questions.yaml").read_text())["questions"]


@pytest.fixture(scope="module")
def loaded():
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
    load(fetch(DOC, ROOT / "data"), DOC, apply=True)
    yield
    with neo4j_session() as session:
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                    {"p": f"{DOC.prefix}:"}).consume()
        session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": DOC.prefix}).consume()


@pytest.mark.parametrize("embeddings", [False, True], ids=["names-and-words", "blended"])
def test_every_passage_for_every_eval_question_is_a_slice_of_its_section(loaded, embeddings):
    retriever = CanonRetriever(book=DOC.prefix, limit=DEFAULT_LIMIT, embeddings=embeddings)
    checked = 0
    not_slices = []
    answered_nothing = []
    with neo4j_session() as session:
        for question in QUESTIONS:
            passages = retriever.retrieve(question["question"]).passages
            if question.get("sections") and not passages:
                answered_nothing.append(question["id"])
            for passage in passages:
                row = session.run("MATCH (s:Section {id:$id}) RETURN s.text AS t",
                                  {"id": passage.section_id}).single()
                checked += 1
                if row is None or not passage.text or passage.text not in row["t"]:
                    not_slices.append((question["id"], passage.section_id))
    assert answered_nothing == []
    assert checked > len(QUESTIONS)
    assert not_slices == []
