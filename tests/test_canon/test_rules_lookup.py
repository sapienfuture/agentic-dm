"""Rules lookup on a small rulebook written by the real SRD loader.

Real Neo4j (the test instance), a synthetic report and a prefix of its own, so
nothing the development database holds is touched and no book text is stored.
"""

import pytest

from backend.canon.retrieval import CanonRetriever
from backend.canon.srd import Entry, Report
from backend.core.config import settings
from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA
from backend.scripts.embed_sections import embed_book
from backend.scripts.load_srd import write
from backend.system.dnd5e import RULE_DOCUMENTS

pytestmark = pytest.mark.neo4j

PREFIX = "pytest-rules"
NAMES = ["Grappled [Condition]", "Grappled", "Fireball", "Dead", "Bloodied"]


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
            Entry("Dead", "RULE", "Rules Glossary", 3,
                  "A dead creature has no Hit Points and can't regain them."),
            Entry("Bloodied", "RULE", "Rules Glossary", 4,
                  "A creature is Bloodied while it has half its Hit Points or fewer."),
        ])
    with neo4j_session() as session:
        for statement in GRAPH_SCHEMA["indexes"]:
            session.run(statement).consume()
        _wipe(session)
        write(report, RULE_DOCUMENTS["srd52"], prefix=PREFIX)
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


class MeaningOfHalf:
    """A stand-in model: "half" and "bloodied" mean the same; nothing else means anything."""

    DIMS = settings.local_embedding_dimensions
    SAME = {"half", "bloodied"}

    def _vector(self, text):
        words = {w.strip(".,?'\"").lower() for w in text.split()}
        vector = [0.0] * self.DIMS
        vector[0] = float(len(words & self.SAME))
        vector[self.DIMS - 1] = 0.0 if vector[0] else 1.0
        return vector

    def embed_documents(self, texts):
        return [self._vector(t) for t in texts]

    def embed_query(self, text):
        return self._vector(text)


BLOODIED = f"{PREFIX}:rules-glossary/bloodied"
DEAD = f"{PREFIX}:rules-glossary/dead"


def _first(question, embeddings):
    retriever = CanonRetriever(book=PREFIX, embeddings=embeddings, embedder=MeaningOfHalf())
    return retriever.retrieve(question).section_ids[0]


def test_a_rule_named_only_in_lower_case_gives_way_to_the_one_the_question_means(book):
    """"half dead" names the Dead rule only as an ordinary word; it means Bloodied."""
    embed_book(PREFIX, embedder=MeaningOfHalf())
    assert _first("What does it mean when a monster is half dead?", True) == BLOODIED


def test_without_embeddings_a_lower_case_name_still_leads(book):
    assert _first("What does it mean when a monster is half dead?", False) == DEAD


def test_a_rule_named_with_its_capital_leads_even_when_meaning_points_elsewhere(book):
    embed_book(PREFIX, embedder=MeaningOfHalf())
    assert _first("What does Dead mean for a monster at half health?", True) == DEAD


def test_a_lower_case_name_stays_in_the_budget_when_meaning_disagrees(book):
    embed_book(PREFIX, embedder=MeaningOfHalf())
    retriever = CanonRetriever(book=PREFIX, embeddings=True, embedder=MeaningOfHalf())
    result = retriever.retrieve("what happens when a creature is grappled?")
    assert f"{PREFIX}:rules-glossary/grappled-condition" in result.section_ids


def test_a_section_both_paths_found_keeps_the_names_the_graph_found_it_by(book):
    embed_book(PREFIX, embedder=MeaningOfHalf())
    retriever = CanonRetriever(book=PREFIX, embeddings=True, embedder=MeaningOfHalf())
    # "bloodied" names the rule in lower case, and meaning finds the same section first.
    result = retriever.retrieve("when is a monster bloodied?")
    assert result.section_ids[0] == BLOODIED
    assert result.passages[0].entity_ids == (f"{PREFIX}:bloodied",)


def test_in_an_anthology_meaning_never_jumps_ahead_of_the_names(book):
    """A nearest section there may belong to another adventure."""
    embed_book(PREFIX, embedder=MeaningOfHalf())
    retriever = CanonRetriever(book=PREFIX, embeddings=True, embedder=MeaningOfHalf())
    retriever._is_anthology = True
    result = retriever.retrieve("What does it mean when a monster is half dead?")
    assert result.section_ids[0] == DEAD
