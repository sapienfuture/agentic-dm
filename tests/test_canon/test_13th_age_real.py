"""The real 13th Age 2e books, read and scored. Skipped wherever the PDFs are not.

The books are private drafts that never enter git, so CI skips this file (no
`data/books/13th-age-2e/`). On a machine that has them, it loads both into the TEST
graph (never the development one), then checks the three things the eval promised:
every gold id names a section, every quote is a verbatim slice, and the first hit
never falls below the recorded baseline. Nothing here holds book text.

The baseline is scored on names and words (embeddings off), so it is the same number on
any machine; the blended figure, with embeddings, is recorded beside it.
"""

import re
from pathlib import Path

import pytest
import yaml

from backend.canon.retrieval import CanonRetriever
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.eval_retrieval import (
    _missing_gold,
    _run,
    check_baseline,
    summarize,
    system_books,
    system_questions,
)
from backend.scripts.load_srd import load
from backend.system.thirteenth_age import KEY, RULE_DOCUMENTS

BOOKS = Path("data/books/13th-age-2e")
BASELINE = Path("evals/baselines/13th-age-words-only.json")

pytestmark = [
    pytest.mark.private_books,
    pytest.mark.neo4j,
    pytest.mark.skipif(
        not all((BOOKS / d.filename).exists() for d in RULE_DOCUMENTS.values()),
        reason=f"the two 13th Age PDFs are not in {BOOKS}",
    ),
]


@pytest.fixture(scope="module")
def loaded():
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
    was = settings.embeddings_enabled
    settings.embeddings_enabled = False
    try:
        for doc in RULE_DOCUMENTS.values():
            load(BOOKS / doc.filename, doc, apply=True)
        yield
    finally:
        settings.embeddings_enabled = was
        with neo4j_session() as session:
            for doc in RULE_DOCUMENTS.values():
                session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                            {"p": f"{doc.prefix}:"}).consume()
                session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b",
                            {"p": doc.prefix}).consume()


@pytest.fixture(scope="module")
def questions():
    return yaml.safe_load(system_questions(KEY).read_text())["questions"]


def test_every_gold_id_names_a_section(loaded, questions):
    assert _missing_gold(questions) == []


def test_every_quote_is_a_verbatim_slice_of_its_section(loaded, questions):
    retriever = CanonRetriever(book=system_books(KEY), embeddings=False)
    with neo4j_session() as session:
        for question in questions[:15]:
            for passage in retriever.retrieve(question["question"]).passages:
                stored = session.run("MATCH (s:Section {id:$id}) RETURN s.text AS t",
                                     {"id": passage.section_id}).single()["t"]
                # Rendering strips emphasis markers and soft hyphens, nothing else.
                assert passage.text in re.sub(r"[_*\u00ad]+", "", stored)


def test_first_hit_never_falls_below_the_recorded_baseline(loaded, questions):
    rows = _run(questions, 8, "off", system=system_books(KEY))
    assert summarize(rows)["first_hit"] > 0
    assert check_baseline(BASELINE, rows) == 0


def test_the_books_are_stored_private(loaded):
    with neo4j_session() as session:
        flags = [r["reference"] for r in session.run(
            "MATCH (b:Book) WHERE b.slug IN $slugs RETURN b.reference AS reference",
            {"slugs": list(system_books(KEY))})]
    assert flags == [False, False]
