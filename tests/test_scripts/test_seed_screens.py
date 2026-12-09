"""The screen seed: one 13th Age 2e table a screenshot can trust, on the test Neo4j only.

A design review that screenshots an empty Solo screen scores nothing real, so the seed
has to leave every part of that screen something to show: a filled sheet, a log with a
turn and a roll in it, and a battle on so the escalation die is up. And it writes only
where a write is cheap: the test instance on 7688, never the development database.
"""

import pytest

from backend.campaign import characters, solo_log
from backend.core.config import settings
from backend.core.database import neo4j_session, read_only_session
from backend.scripts import seed_screens

SLUG = "pytest-seed-screens"


@pytest.fixture
def clean():
    def wipe():
        with neo4j_session() as s:
            s.execute_write(lambda tx: seed_screens.remove(tx, SLUG))

    wipe()
    yield
    wipe()


def _sessions(slug: str) -> list[dict]:
    with read_only_session() as s:
        return [dict(r) for r in s.run(
            "MATCH (x:SoloSession {campaign:$slug}) RETURN x.id AS id, x.pc AS pc",
            {"slug": slug})]


@pytest.mark.neo4j
def test_the_seed_leaves_every_part_of_the_solo_screen_something_to_show(clean):
    made = seed_screens.seed(SLUG)

    with read_only_session() as s:
        system = s.run("MATCH (c:Campaign {slug:$slug}) RETURN c.system AS system",
                       {"slug": SLUG}).single()["system"]
        roster = characters.roster(s, slug=SLUG)
        events = solo_log.events(s, session_id=made["session"])
        battle = solo_log.battle(s, session_id=made["session"])

    assert system == "13th-age-2e"
    assert [c["id"] for c in roster] == [made["pc"]]
    hero = roster[0]
    assert hero["active"]
    sheet = hero["vitals"]
    # A filled sheet, not the defaults: every group the panel draws has something in it.
    assert sheet["class"] and sheet["kin"] and sheet["one_unique_thing"]
    assert sheet["hp_max"] > 1 and sheet["hp_current"] < sheet["hp_max"]
    assert sheet["backgrounds"] and sheet["icon_relationships"]
    assert {p["usage"] for p in sheet["powers"]} >= {"at-will", "per battle", "daily"}
    kinds = [e["kind"] for e in events]
    assert "turn" in kinds and "roll" in kinds and "sheet_change" not in kinds
    assert all(e["reply"] for e in events if e["kind"] == "turn")
    assert battle is not None and battle["escalation"] >= 1
    # The states a review must see: one ruling the GM made, and a status word.
    assert any(e.get("rulings") for e in events if e["kind"] == "turn")
    assert hero["labels"]


@pytest.mark.neo4j
def test_seeding_again_starts_the_table_over_rather_than_stacking(clean):
    first = seed_screens.seed(SLUG)
    with read_only_session() as s:
        once = solo_log.events(s, session_id=first["session"])
    second = seed_screens.seed(SLUG)
    assert second["pc"] == first["pc"]
    assert [s["id"] for s in _sessions(SLUG)] == [second["session"]]
    with read_only_session() as s:
        again = solo_log.events(s, session_id=second["session"])
    assert [e["kind"] for e in again] == [e["kind"] for e in once]


def test_it_refuses_the_development_database_before_connecting(monkeypatch, capsys):
    monkeypatch.setattr(settings, "neo4j_uri", "bolt://localhost:7687")

    def never(*_a, **_k):
        raise AssertionError("connected to the development database")

    monkeypatch.setattr(seed_screens, "neo4j_session", never)
    assert seed_screens.main(["--slug", SLUG]) == 2
    assert "7688" in capsys.readouterr().err
    with pytest.raises(seed_screens.Refused):
        seed_screens.seed(SLUG)


@pytest.mark.parametrize("uri", ["bolt://localhost", "neo4j://db.example:7687",
                                 "bolt://localhost:17688"])
def test_any_port_but_7688_is_refused(monkeypatch, uri):
    monkeypatch.setattr(settings, "neo4j_uri", uri)
    with pytest.raises(seed_screens.Refused):
        seed_screens.check_target(SLUG)


def test_a_slug_the_suite_would_take_for_a_real_game_is_refused(monkeypatch):
    # The suite refuses to run beside any campaign whose slug isn't `pytest...`.
    monkeypatch.setattr(settings, "neo4j_uri", "bolt://localhost:7688")
    with pytest.raises(seed_screens.Refused):
        seed_screens.check_target("my-table")
