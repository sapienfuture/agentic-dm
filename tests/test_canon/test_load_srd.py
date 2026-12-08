"""Loading an SRD writes a public rulebook that records its edition and licence.

Real Neo4j (the test instance), a synthetic report, and a prefix of its own so
nothing the development database holds is touched.
"""

import pytest

from backend.canon.srd import Entry, Report
from backend.core.database import neo4j_session
from backend.scripts.load_srd import write
from backend.system.dnd5e import DOCUMENTS

PREFIX = "pytest-srdload"


def _wipe(session):
    session.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                {"p": PREFIX}).consume()
    session.run("MATCH (b:Book) WHERE b.slug STARTS WITH $p DETACH DELETE b",
                {"p": PREFIX}).consume()
    # An alias is global; drop only the ones this file wrote and nothing answers to.
    session.run(
        "MATCH (a:Alias) WHERE a.name IN ['Fireball', 'Blinded', 'Blinded [Condition]', "
        "'Potions of Healing', 'Potion of Healing', 'Tiers of Play', 'Tier of Play'] "
        "AND NOT (a)-[:ALIAS_OF]->() DETACH DELETE a").consume()


@pytest.fixture
def session():
    with neo4j_session() as s:
        _wipe(s)
        yield s
        _wipe(s)


def _report():
    return Report(
        chapters=["Spells", "Rules Glossary"],
        entries=[
            Entry("Fireball", "SPELL", "Spells", 107, "Boom."),
            Entry("Blinded [Condition]", "RULE", "Rules Glossary", 177, "Can't see."),
        ])


@pytest.mark.parametrize("key,edition", [("srd52", "2024"), ("srd51", "2014")])
def test_every_book_and_section_records_its_edition_public_and_licence(
        session, key, edition):
    doc = DOCUMENTS[key]
    write(_report(), doc, prefix=PREFIX)

    book = session.run("MATCH (b:Book {slug:$p}) RETURN b", {"p": PREFIX}).single()["b"]
    assert book["edition"] == edition == doc.edition
    assert book["reference"] is True
    assert book["licence"] == doc.licence

    sections = session.run(
        "MATCH (:Book {slug:$p})-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(s:Section) "
        "RETURN s.edition AS edition", {"p": PREFIX}).data()
    assert len(sections) == 2
    assert {s["edition"] for s in sections} == {edition}


def test_a_condition_answers_to_its_bare_name_too(session):
    write(_report(), DOCUMENTS["srd52"], prefix=PREFIX)
    names = {r["n"] for r in session.run(
        "MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity) WHERE e.id STARTS WITH $p "
        "RETURN a.name AS n", {"p": PREFIX})}
    assert {"Blinded [Condition]", "Blinded", "Fireball"} <= names


def test_two_documents_with_the_same_chapter_titles_load_side_by_side_and_reload_alone(session):
    write(_report(), DOCUMENTS["srd51"], prefix=f"{PREFIX}-a")
    write(_report(), DOCUMENTS["srd52"], prefix=f"{PREFIX}-b")
    write(_report(), DOCUMENTS["srd52"], prefix=f"{PREFIX}-b")
    left = session.run("MATCH (b:Book {slug:$p}) RETURN b.edition AS e",
                       {"p": f"{PREFIX}-a"}).single()
    assert left["e"] == "2014"


def _section_ids(session):
    return {r["id"] for r in session.run(
        "MATCH (s:Section) WHERE s.id STARTS WITH $p RETURN s.id AS id",
        {"p": PREFIX})}


def test_a_section_id_names_its_chapter_and_entry_not_its_position(session):
    """Eval gold is section ids, so an id must not move when the reader finds
    a new entry or the order changes."""
    write(_report(), DOCUMENTS["srd52"], prefix=PREFIX)
    assert _section_ids(session) == {
        f"{PREFIX}:spells/fireball", f"{PREFIX}:rules-glossary/blinded-condition"}


def test_reordering_or_adding_entries_leaves_every_section_id_alone(session):
    first = _report()
    write(first, DOCUMENTS["srd52"], prefix=PREFIX)
    before = _section_ids(session)

    extra = Entry("Acid Arrow", "SPELL", "Spells", 100, "Zap.")
    write(Report(chapters=first.chapters,
                 entries=[extra, *reversed(first.entries)]),
          DOCUMENTS["srd52"], prefix=PREFIX)
    assert before <= _section_ids(session)


def test_a_repeated_name_gets_its_own_section_id(session):
    report = Report(chapters=["Spells"], entries=[
        Entry("Shield", "SPELL", "Spells", 1, "One."),
        Entry("Shield", "SPELL", "Spells", 2, "Two.")])
    write(report, DOCUMENTS["srd52"], prefix=PREFIX)
    assert _section_ids(session) == {
        f"{PREFIX}:spells/shield", f"{PREFIX}:spells/shield-2"}


def test_the_same_name_in_two_chapters_keeps_a_plain_id_in_each(session):
    report = Report(chapters=["Spells", "Rules Glossary"], entries=[
        Entry("Resistance", "SPELL", "Spells", 1, "One."),
        Entry("Resistance", "RULE", "Rules Glossary", 2, "Two.")])
    write(report, DOCUMENTS["srd52"], prefix=PREFIX)
    assert _section_ids(session) == {
        f"{PREFIX}:spells/resistance", f"{PREFIX}:rules-glossary/resistance"}


def test_a_plural_item_name_answers_to_its_singular_too(session):
    """`Potions of Healing` is the entry; a player asks about a Potion of Healing."""
    report = Report(chapters=["Magic Items"], entries=[
        Entry("Potions of Healing", "ITEM", "Magic Items", 1, "Glows red.")])
    write(report, DOCUMENTS["srd52"], prefix=PREFIX)
    names = {r["n"] for r in session.run(
        "MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity) WHERE e.id STARTS WITH $p "
        "RETURN a.name AS n", {"p": PREFIX})}
    assert names == {"Potions of Healing", "Potion of Healing"}


def test_only_an_item_gets_a_singular_name(session):
    report = Report(chapters=["Rules Glossary"], entries=[
        Entry("Tiers of Play", "RULE", "Rules Glossary", 1, "Levels.")])
    write(report, DOCUMENTS["srd52"], prefix=PREFIX)
    names = {r["n"] for r in session.run(
        "MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity) WHERE e.id STARTS WITH $p "
        "RETURN a.name AS n", {"p": PREFIX})}
    assert names == {"Tiers of Play"}


def test_the_book_carries_the_systems_phrase_table_for_canon_to_read(session):
    import json

    from backend.system.dnd5e import RULE_PHRASES

    write(_report(), DOCUMENTS["srd52"], prefix=PREFIX)
    stored = session.run("MATCH (b:Book {slug:$p}) RETURN b.rule_phrases AS t",
                         {"p": PREFIX}).single()["t"]
    assert json.loads(stored) == {k: list(v) for k, v in RULE_PHRASES.items()}
