"""Rules lookup on a small rulebook written by the real SRD loader.

Real Neo4j (the test instance), a synthetic report and a prefix of its own, so
nothing the development database holds is touched and no book text is stored.
"""

import pytest

from backend.canon.retrieval import CanonRetriever
from backend.canon.srd import Entry, Report
from backend.core.database import neo4j_session
from backend.scripts.load_srd import write
from backend.system.dnd5e import DOCUMENTS

pytestmark = pytest.mark.neo4j

PREFIX = "pytest-rules"
NAMES = ["Grappled [Condition]", "Grappled", "Fireball"]


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                {"p": f"{PREFIX}:"}).consume()
    session.run("MATCH (b:Book {slug:$p}) DETACH DELETE b", {"p": PREFIX}).consume()
    session.run("MATCH (a:Alias) WHERE a.name IN $names AND NOT (a)-[:ALIAS_OF]->() "
                "DETACH DELETE a", {"names": NAMES}).consume()


@pytest.fixture
def book():
    report = Report(
        chapters=["Spells", "Rules Glossary"],
        entries=[
            Entry("Fireball", "SPELL", "Spells", 1,
                  "A bright streak flashes to a point you choose and blossoms into flame."),
            Entry("Grappled [Condition]", "RULE", "Rules Glossary", 2,
                  "While Grappled, your Speed is 0 and you can't increase it."),
        ])
    with neo4j_session() as session:
        _wipe(session)
        write(report, DOCUMENTS["srd52"], prefix=PREFIX)
        yield session
        _wipe(session)


def _stored_ids(session):
    return {r["id"] for r in session.run(
        "MATCH (s:Section) WHERE s.id STARTS WITH $p RETURN s.id AS id", {"p": f"{PREFIX}:"})}


def test_a_named_rule_is_cited_by_the_id_its_section_was_stored_under(book):
    """Eval gold is the stored id, so a citation that rebuilds one cannot match it."""
    result = CanonRetriever(book=PREFIX, embeddings=False).retrieve(
        "What happens to a creature that is Grappled?")
    assert result.section_ids
    assert set(result.section_ids) <= _stored_ids(book)
    assert result.section_ids[0] == f"{PREFIX}:rules-glossary/grappled-condition"


def test_a_section_found_by_name_and_by_words_appears_once(book):
    result = CanonRetriever(book=PREFIX, embeddings=False).retrieve(
        "What happens to a creature that is Grappled?")
    assert len(result.section_ids) == len(set(result.section_ids))
