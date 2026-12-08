"""The sheet follows the campaign's system, and every change it takes is logged.

A 13th Age table has a 13th Age sheet; a 5e table keeps today's vitals. Each field a
write changes appends one `:SheetChange`; a write that changes nothing logs nothing, and
a refused write leaves the sheet and the log as they were.
"""

import pytest

from backend.campaign import characters, roles, store
from backend.core.database import neo4j_session

AGE = "test-sheet-13a"
FIVE = "test-sheet-5e"
AT = "2026-12-08T00:00:00+00:00"


def _cleanup(s, slug):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": slug}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": slug}).consume()


@pytest.fixture
def tables():
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)
        s.run("CREATE (:Campaign {slug:$slug, name:'Age', system:'13th-age-2e'})",
              {"slug": AGE}).consume()
        s.run("CREATE (:Campaign {slug:$slug, name:'Five'})", {"slug": FIVE}).consume()
        for slug in (AGE, FIVE):
            s.execute_write(lambda tx, slug=slug: roles.seat(
                tx, slug=slug, reader="kira", role=roles.PLAYER))
    yield
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)


def _mint(s, slug=AGE, name="Alyssa", hp_max=33):
    return s.execute_write(lambda tx: characters.create(
        tx, slug=slug, player="kira", name=name, hp_max=hp_max, by="kira", at=AT))


def _write(s, pc, fields, slug=AGE, by="kira", why=None):
    return s.execute_write(lambda tx: characters.write_state(
        tx, slug=slug, pc=pc, fields=fields, by=by, at=AT, why=why))


def _log(s, pc, slug=AGE):
    return s.execute_read(lambda tx: characters.change_log(tx, slug=slug, pc=pc))


def _vitals(s, pc, slug=AGE):
    return s.execute_read(lambda tx: characters.one(tx, slug=slug, pc=pc))["vitals"]


@pytest.mark.neo4j
def test_a_13th_age_character_is_born_with_the_13th_age_sheet(tables):
    with neo4j_session() as s:
        made = _mint(s)
        vitals = _vitals(s, made["id"])
        assert vitals["hp_current"] == 33 and vitals["hp_max"] == 33
        assert vitals["recoveries"] == vitals["recoveries_max"]
        assert vitals["level"] == 1 and vitals["skulls"] == 0
        assert vitals["powers"] == [] and vitals["icon_relationships"] == []
        assert "hit_dice_left" not in vitals and "saves_ok" not in vitals


@pytest.mark.neo4j
def test_a_5e_character_keeps_exactly_todays_vitals(tables):
    with neo4j_session() as s:
        made = _mint(s, slug=FIVE, name="Vex", hp_max=27)
        assert _vitals(s, made["id"], slug=FIVE) == {
            "hp_current": 27, "hp_max": 27, "temp": 0, "hit_dice_left": 0,
            "saves_ok": 0, "saves_fail": 0, "conditions": [], "notes": ""}


@pytest.mark.neo4j
def test_a_13th_age_table_refuses_hit_dice_and_takes_recoveries(tables):
    with neo4j_session() as s:
        made = _mint(s)
        with pytest.raises(ValueError, match="hit_dice_left"):
            _write(s, made["id"], {"hit_dice_left": 2})
        got = _write(s, made["id"], {"recoveries": 7})
        assert got["vitals"]["recoveries"] == 7
        assert _vitals(s, made["id"])["recoveries"] == 7


@pytest.mark.neo4j
def test_every_changed_field_leaves_exactly_one_entry_with_from_to_and_why(tables):
    with neo4j_session() as s:
        made = _mint(s)
        _write(s, made["id"], {"hp_current": 20, "recoveries": 7, "notes": ""},
               by="the-dm", why="roll:abc123")
        log = _log(s, made["id"])
        assert sorted((e["field"], e["from"], e["to"]) for e in log) == [
            ("hp_current", 33, 20), ("recoveries", 8, 7)]  # notes was already ""
        for entry in log:
            assert entry["why"] == "roll:abc123"
            assert entry["by"] == "the-dm" and entry["at"] == AT
            assert entry["pc"] == made["id"] and entry["campaign"] == AGE


@pytest.mark.neo4j
def test_the_log_reads_newest_first_and_holds_record_lists_whole(tables):
    with neo4j_session() as s:
        made = _mint(s)
        smite = [{"name": "Smite", "usage": "per battle", "used": 0, "notes": ""}]
        _write(s, made["id"], {"powers": smite}, why="manual")
        used = [dict(smite[0], used=1)]
        _write(s, made["id"], {"powers": used}, why="turn:7")
        log = _log(s, made["id"])
        assert [e["why"] for e in log] == ["turn:7", "manual"]
        assert log[0]["from"] == smite and log[0]["to"] == used
        assert log[1]["from"] == [] and log[1]["to"] == smite


@pytest.mark.neo4j
def test_a_write_that_changes_nothing_logs_nothing(tables):
    with neo4j_session() as s:
        made = _mint(s)
        _write(s, made["id"], {"hp_current": 33, "conditions": []})
        assert _log(s, made["id"]) == []


@pytest.mark.neo4j
def test_a_refused_write_leaves_the_sheet_and_the_log_untouched(tables):
    with neo4j_session() as s:
        made = _mint(s)
        _write(s, made["id"], {"hp_current": 30})
        before_sheet, before_log = _vitals(s, made["id"]), _log(s, made["id"])
        for junk in ({"hp_current": 10, "hit_dice_left": 1},     # one unknown field
                     {"hp_current": 10, "skulls": 9},            # one out of range
                     {"powers": [{"name": "Smite", "usage": "weekly"}]}):
            with pytest.raises(ValueError):
                _write(s, made["id"], junk)
        assert _vitals(s, made["id"]) == before_sheet
        assert _log(s, made["id"]) == before_log


@pytest.mark.neo4j
def test_a_5e_write_is_logged_too(tables):
    with neo4j_session() as s:
        made = _mint(s, slug=FIVE, name="Vex", hp_max=27)
        _write(s, made["id"], {"conditions": ["poisoned"]}, slug=FIVE)
        [entry] = _log(s, made["id"], slug=FIVE)
        assert (entry["field"], entry["from"], entry["to"], entry["why"]) == (
            "conditions", [], ["poisoned"], None)


@pytest.mark.neo4j
def test_delete_campaign_sweeps_the_change_log(tables):
    with neo4j_session() as s:
        made = _mint(s)
        _write(s, made["id"], {"hp_current": 1})
        counts = s.execute_write(lambda tx: store.delete_campaign(tx, AGE))
        assert counts["SheetChange"] == 1
        left = s.run("MATCH (n:SheetChange {campaign:$slug}) RETURN count(n) AS n",
                     {"slug": AGE}).single()["n"]
        assert left == 0
