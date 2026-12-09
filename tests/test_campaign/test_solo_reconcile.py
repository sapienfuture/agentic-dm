"""The solo reconcile check: the GM's words against the roll log, the sheet and its log.

Each test builds a small session with the campaign layer, then asks `reconcile` what
doesn't agree. A clean session gives nothing; each planted fault gives exactly its line.
"""

import pytest

from backend.campaign import characters, roles, solo_changes, solo_log, solo_reconcile
from backend.core.database import neo4j_session

SLUG = "test-solo-reconcile"
PC = f"hb:{SLUG}:alyssa"
AT = "2026-12-08T00:00:00+00:00"


def _cleanup(s):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()


@pytest.fixture
def session():
    with neo4j_session() as s:
        _cleanup(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'R', system:'13th-age-2e'})",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira",
                                              role=roles.PLAYER))
        s.execute_write(lambda tx: characters.create(
            tx, slug=SLUG, player="kira", name="Alyssa", hp_max=33, by="kira", at=AT))
        found = s.execute_write(lambda tx: solo_log.start(tx, slug=SLUG, pc=PC, at=AT))
    yield found
    with neo4j_session() as s:
        _cleanup(s)


def _w(fn, **kw):
    with neo4j_session() as s:
        return s.execute_write(lambda tx: fn(tx, at=AT, **kw))


def _turn(session, reply, player="I act."):
    started = _w(solo_log.append, session_id=session["id"], kind="turn",
                 data={"player": player, "reply": None, "checks": []})
    return started


def _say(session, started, reply):
    _w(solo_log.finish_turn, event_id=started["id"], reply=reply, checks=[])


def _roll(session, expression, total):
    return _w(solo_log.append, session_id=session["id"], kind="roll", data={
        "expression": expression, "dice": [], "modifier": 0, "total": total,
        "critical": False, "reason": "", "who": "gm"})


def _change(session, started, changes):
    return _w(solo_changes.change, session_id=session["id"], changes=changes,
              reason="a hit", source=started["id"])


def _check(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_reconcile.reconcile(
            tx, session_id=session["id"]))


@pytest.mark.neo4j
def test_a_session_that_agrees_with_its_words_is_clean(session):
    t = _turn(session, "")
    _roll(session, "1d20+4", 17)
    _change(session, t, [{"field": "hp_current", "delta": -6},
                         {"field": "conditions", "add": ["dazed"]}])
    _say(session, t, "You hit [1d20+4 = 17]. The ogre's reply drops you to 27 HP and "
                     "you're dazed.")
    assert _check(session) == []


@pytest.mark.neo4j
def test_a_roll_with_no_roll_event_is_reported_on_its_turn(session):
    t = _turn(session, "")
    _roll(session, "1d20+4", 17)
    _say(session, t, "You swing [1d20+4 = 19] and the blade bites.")
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(t["seq"], "roll")]
    assert "1d20+4 = 19" in found[0].detail
    assert found[0].line().startswith(f"seq {t['seq']}: roll:")


@pytest.mark.neo4j
def test_a_roll_logged_in_another_turn_does_not_count(session):
    first = _turn(session, "")
    _roll(session, "1d20+4", 17)
    _say(session, first, "[1d20+4 = 17]")
    second = _turn(session, "")
    _say(session, second, "Again: [1d20+4 = 17].")
    assert [(m.seq, m.kind) for m in _check(session)] == [(second["seq"], "roll")]


@pytest.mark.neo4j
def test_an_hp_the_sheet_never_held_is_reported(session):
    t = _turn(session, "")
    _change(session, t, [{"field": "hp_current", "delta": -6}])
    _say(session, t, "You are down to 22 HP now.")
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(t["seq"], "number")]
    assert "22" in found[0].detail and "current HP" in found[0].detail


@pytest.mark.neo4j
def test_an_hp_the_sheet_held_during_the_turn_is_fine_and_so_is_damage(session):
    t = _turn(session, "")
    _change(session, t, [{"field": "hp_current", "delta": -6}])
    _say(session, t, "You take 6 HP of damage, from 33 HP to 27 HP, with 8 recoveries left.")
    assert _check(session) == []


@pytest.mark.neo4j
def test_recoveries_and_loose_wording_are_checked_too(session):
    t = _turn(session, "")
    _say(session, t, "You still have 3 recoveries left, and HP: 12.")
    kinds = sorted(m.detail.split(":")[0] for m in _check(session))
    assert len(kinds) == 2


@pytest.mark.neo4j
def test_a_condition_the_sheet_lacks_is_reported_and_a_lost_one_too(session):
    t = _turn(session, "")
    _say(session, t, "The spores hit and you're dazed. You are no longer hindered.")
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(t["seq"], "condition")]
    assert "dazed" in found[0].detail
    _change(session, t, [{"field": "conditions", "add": ["hindered"]}])
    t2 = _turn(session, "")
    _say(session, t2, "You are no longer hindered.")
    assert {m.seq for m in _check(session)} == {t["seq"], t2["seq"]}


@pytest.mark.neo4j
def test_a_sheet_change_with_no_log_entry_is_reported(session):
    t = _turn(session, "")
    event = _change(session, t, [{"field": "hp_current", "delta": -2}])
    with neo4j_session() as s:
        s.run("MATCH (:Entity:PC {id:$pc, campaign:$slug})-[:SHEET_CHANGE]->(c:SheetChange) "
              "DETACH DELETE c", {"pc": PC, "slug": SLUG}).consume()
    found = _check(session)
    assert [(m.seq, m.kind) for m in found] == [(event["seq"], "log")]


@pytest.mark.neo4j
def test_a_proposal_is_pending_not_held_and_replay_matches_the_sheet(session):
    t = _turn(session, "")
    _change(session, t, [{"field": "hp_current", "delta": -30}])
    proposal = _change(session, t, [{"field": "hp_current", "delta": -40}])
    assert proposal["status"] == "proposed"
    _say(session, t, "You are at 3 HP. The next blow would take you to -37 HP.")
    # 3 HP held; -37 is the proposal's, which the sheet doesn't hold yet.
    assert [m.kind for m in _check(session)] == ["number"]
    with neo4j_session() as s:
        end = s.execute_read(lambda tx: solo_reconcile.replay(tx, session_id=session["id"]))
        sheet = s.execute_read(lambda tx: characters.one(tx, slug=SLUG, pc=PC))["vitals"]
    assert end["hp_current"] == sheet["hp_current"] == 3
    _w(solo_changes.accept, session_id=session["id"], change_id=proposal["id"])
    with neo4j_session() as s:
        end = s.execute_read(lambda tx: solo_reconcile.replay(tx, session_id=session["id"]))
        sheet = s.execute_read(lambda tx: characters.one(tx, slug=SLUG, pc=PC))["vitals"]
    assert end["hp_current"] == sheet["hp_current"] == -37
