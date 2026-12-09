"""Loading the 13th Age books stores them private, and one retriever reads both.

Real test Neo4j, synthetic reports, and prefixes of their own.
"""

import pytest

from backend.canon.retrieval import CanonRetriever
from backend.canon.srd import Entry, Report
from backend.core.database import neo4j_session
from backend.scripts.eval_retrieval import system_books, system_questions
from backend.scripts.load_srd import write
from backend.system.thirteenth_age import RULE_DOCUMENTS

PREFIXES = ("pytest-13a-one", "pytest-13a-two")


def _wipe(session):
    for p in PREFIXES:
        session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                    {"p": f"{p}:"}).consume()
        session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": p}).consume()
    session.run("MATCH (a:Alias) WHERE a.name IN ['Zorblat Field', 'Quillfang'] "
                "AND NOT (a)-[:ALIAS_OF]->() DETACH DELETE a").consume()


@pytest.fixture
def session():
    with neo4j_session() as s:
        _wipe(s)
        yield s
        _wipe(s)


def _report(name, text):
    return Report(chapters=["Combat Rules"],
                  entries=[Entry(name, "RULE", "Combat Rules", 1, text)])


def test_a_private_book_is_stored_not_public(session):
    write(_report("Zorblat Field", "A zorblat field hums."),
          RULE_DOCUMENTS["heroes-handbook"], prefix=PREFIXES[0])
    book = session.run("MATCH (b:Book {slug:$p}) RETURN b",
                       {"p": PREFIXES[0]}).single()["b"]
    assert book["reference"] is False
    assert book["edition"] == "2e-draft-2025-05"


def test_section_ids_follow_the_agreed_scheme(session):
    write(_report("Zorblat Field", "A zorblat field hums."),
          RULE_DOCUMENTS["heroes-handbook"], prefix=PREFIXES[0])
    ids = [r["id"] for r in session.run(
        "MATCH (s:Section) WHERE s.id STARTS WITH $p RETURN s.id AS id",
        {"p": PREFIXES[0]})]
    assert ids == [f"{PREFIXES[0]}:combat-rules/zorblat-field"]


def test_one_retriever_reads_every_book_of_a_system_and_a_single_one_stays_scoped(session):
    write(_report("Zorblat Field", "A zorblat field hums."),
          RULE_DOCUMENTS["heroes-handbook"], prefix=PREFIXES[0])
    write(_report("Quillfang", "A quillfang bites hard."),
          RULE_DOCUMENTS["gm-guide"], prefix=PREFIXES[1])

    both = CanonRetriever(book=PREFIXES, embeddings=False)
    assert both.retrieve("zorblat field").section_ids[0].startswith(PREFIXES[0])
    assert both.retrieve("quillfang").section_ids[0].startswith(PREFIXES[1])

    only_one = CanonRetriever(book=PREFIXES[0], embeddings=False)
    assert not any(s.startswith(PREFIXES[1])
                   for s in only_one.retrieve("quillfang").section_ids)


def test_the_eval_scores_a_system_as_its_books_together():
    assert system_books("13th-age-2e") == ("13a2hh", "13a2gmg")
    assert system_questions("13th-age-2e").name == "rules-questions-13th-age.yaml"


def test_the_per_book_report_prints_only_when_there_are_several(capsys):
    from backend.scripts.eval_retrieval import _print_by_book

    row = {"anchored": False, "hit": True, "rr": 1.0, "needs": "", "hit_path": "",
           "path": "-", "id": "q", "miss_reason": "", "dropped": 0, "first_hit": True,
           "top3": True}
    questions = [{"sections": ["a:x/y"]}, {"sections": ["b:x/y"]}]
    _print_by_book([row], questions[:1], ["a"])
    assert capsys.readouterr().out == ""
    _print_by_book([row, row], questions, ["a", "b"])
    assert "by book" in capsys.readouterr().out
