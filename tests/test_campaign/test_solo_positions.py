"""Battle positions in the solo log: combatants, engagement and moves, rebuilt from the log.

`battle.place` is the one writer. It checks each move against the campaign's system (its
range words, roles and intents) and refuses anything else, writing nothing. A foe's move
carries its intent; leaving engagement names a logged roll. Nothing goes on the sheet.
"""

import pytest

from backend.campaign import battle, characters, roles, solo_log
from backend.core.database import neo4j_session

AGE = "test-positions-13a"
FIVE = "test-positions-5e"
AT = "2026-12-09T00:00:00+00:00"


def _cleanup(s, slug):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": slug}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": slug}).consume()


def _table(s, slug, system):
    _cleanup(s, slug)
    s.run("CREATE (c:Campaign {slug:$slug, name:$slug}) SET c.system = $system",
          {"slug": slug, "system": system}).consume()
    s.execute_write(lambda tx: roles.seat(tx, slug=slug, reader="kira", role=roles.PLAYER))
    s.execute_write(lambda tx: characters.create(
        tx, slug=slug, player="kira", name="Alyssa", hp_max=33, by="kira", at=AT))
    return s.execute_write(lambda tx: solo_log.start(tx, slug=slug, pc=f"hb:{slug}:alyssa",
                                                     at=AT))


@pytest.fixture
def tables():
    with neo4j_session() as s:
        out = {"age": _table(s, AGE, "13th-age-2e"), "five": _table(s, FIVE, None)}
    yield out
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)


def _w(fn, **kw):
    with neo4j_session() as s:
        return s.execute_write(lambda tx: fn(tx, at=AT, **kw))


def _place(session, **args):
    return _w(battle.place, session_id=session["id"], args=args)


def _board(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: battle.board(tx, session_id=session["id"]))


def _by_name(session):
    return {c["name"]: c for c in _board(session)}


def _events(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_log.events(tx, session_id=session["id"]))


def _roll(session, total=14):
    return _w(solo_log.append, session_id=session["id"], kind="roll", data={
        "expression": "1d20", "dice": [{"value": total, "kept": True}], "modifier": 0,
        "total": total, "critical": None, "reason": "disengage", "who": "gm"})


def _fight(session):
    """A battle with a blocker nearby and an archer far away."""
    _w(solo_log.escalate, session_id=session["id"], action="start")
    _place(session, action="add", who="Gate brute", role="blocker", range="nearby")
    _place(session, action="add", who="Ash archer", role="archer", range="far away",
           flees=True)


@pytest.mark.neo4j
def test_combatants_engage_disengage_and_move_in_the_log(tables):
    age = tables["age"]
    _fight(age)
    board = _by_name(age)
    assert board["Gate brute"]["range"] == "nearby" and board["Gate brute"]["role"] == "blocker"
    assert board["Ash archer"]["range"] == "far away" and board["Ash archer"]["flees"] is True
    assert board["Ash archer"]["side"] == "foe" and board["Ash archer"]["bloodied"] is False

    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="intercept")
    board = _by_name(age)
    assert board["Gate brute"]["range"] == "engaged"
    assert board["Gate brute"]["engaged_with"] == ["Alyssa"]

    failed = _roll(age, total=6)
    _place(age, action="disengage", who="Alyssa", roll=failed["id"], success=False)
    assert _by_name(age)["Gate brute"]["engaged_with"] == ["Alyssa"]

    made = _roll(age, total=15)
    out = _place(age, action="disengage", who="alyssa", roll=made["id"])
    assert out["kind"] == "position" and out["roll"] == made["id"]
    board = _by_name(age)
    assert board["Gate brute"]["range"] == "nearby" and board["Gate brute"]["engaged_with"] == []

    _place(age, action="move", who="Ash archer", range="nearby", intent="engage")
    _place(age, action="mark", who="Ash archer")
    assert _by_name(age)["Ash archer"]["bloodied"] is True
    _place(age, action="remove", who="Ash archer", intent="retreat")
    assert set(_by_name(age)) == {"Gate brute"}

    kinds = [e["kind"] for e in _events(age)]
    assert kinds.count("position") == 8


@pytest.mark.neo4j
def test_the_board_is_empty_outside_a_battle_and_cleared_when_it_ends(tables):
    age = tables["age"]
    assert _board(age) is None
    _fight(age)
    _w(solo_log.escalate, session_id=age["id"], action="end")
    assert _board(age) is None
    _w(solo_log.escalate, session_id=age["id"], action="start")
    assert _board(age) == []
    # Position events are not battle events: the escalation die still reads its round.
    _place(age, action="add", who="Mire hound", role="troop", range="nearby")
    with neo4j_session() as s:
        assert s.execute_read(lambda tx: solo_log.battle(tx, session_id=age["id"]))[
            "round"] == 1


REFUSALS = [
    ({"action": "add", "who": "Bog hag", "role": "caster", "range": "close"}, "range"),
    ({"action": "add", "who": "Bog hag", "role": "sniper", "range": "nearby"}, "role"),
    ({"action": "add", "who": "Gate brute", "role": "troop", "range": "nearby"}, "already"),
    ({"action": "move", "who": "Ash archer", "range": "close", "intent": "retreat"}, "range"),
    ({"action": "move", "who": "Nobody", "range": "nearby", "intent": "retreat"}, "Nobody"),
    ({"action": "engage", "who": "Nobody", "target": "Alyssa", "intent": "engage"}, "Nobody"),
    ({"action": "engage", "who": "Gate brute", "target": "Alyssa"}, "intent"),
    ({"action": "engage", "who": "Gate brute", "target": "Alyssa", "intent": "charge"},
     "intent"),
    ({"action": "move", "who": "Ash archer", "range": "nearby"}, "intent"),
    ({"action": "hold", "who": "Ash archer"}, "intent"),
    ({"action": "disengage", "who": "Alyssa"}, "needs a disengage check"),
    ({"action": "disengage", "who": "Alyssa", "roll": "solo-nope#9"}, "no roll"),
    ({"action": "fly", "who": "Ash archer"}, "action"),
    # An intent must fit the move: an engage is never "hold back", a hold never "intercept".
    ({"action": "engage", "who": "Ash archer", "target": "Alyssa", "intent": "hold back"},
     "doesn't fit"),
    ({"action": "hold", "who": "Ash archer", "intent": "intercept"}, "doesn't fit"),
    ({"action": "add", "who": "Bog hag", "role": "caster", "range": "nearby",
      "flees": "false"}, "true or false"),
]


@pytest.mark.neo4j
@pytest.mark.parametrize(("args", "said"), REFUSALS)
def test_a_refused_move_leaves_the_log_untouched(tables, args, said):
    age = tables["age"]
    _fight(age)
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="intercept")
    before = _events(age)
    with pytest.raises(ValueError, match=said):
        _place(age, **args)
    assert _events(age) == before


@pytest.mark.neo4j
def test_leaving_engagement_by_a_plain_move_is_refused(tables):
    age = tables["age"]
    _fight(age)
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    before = _events(age)
    with pytest.raises(ValueError, match="disengage"):
        _place(age, action="move", who="Gate brute", range="far away", intent="retreat")
    assert _events(age) == before


@pytest.mark.neo4j
def test_a_roll_names_one_disengage_only(tables):
    age = tables["age"]
    _fight(age)
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    made = _roll(age)
    _place(age, action="disengage", who="Alyssa", roll=made["id"])
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    before = _events(age)
    with pytest.raises(ValueError, match="roll"):
        _place(age, action="disengage", who="Alyssa", roll=made["id"])
    assert _events(age) == before


@pytest.mark.neo4j
def test_no_move_without_a_battle_and_none_in_a_system_without_positions(tables):
    age, five = tables["age"], tables["five"]
    with pytest.raises(ValueError, match="no battle"):
        _place(age, action="add", who="Gate brute", role="blocker", range="nearby")
    assert _events(age) == []
    with pytest.raises(ValueError, match="no positioning"):
        _place(five, action="add", who="Gate brute", role="blocker", range="nearby")
    assert _events(five) == []


@pytest.mark.neo4j
def test_positions_never_touch_the_sheet(tables):
    age = tables["age"]
    with neo4j_session() as s:
        before = s.execute_read(lambda tx: characters.one(
            tx, slug=AGE, pc=f"hb:{AGE}:alyssa"))["vitals"]
    _fight(age)
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    with neo4j_session() as s:
        after = s.execute_read(lambda tx: characters.one(
            tx, slug=AGE, pc=f"hb:{AGE}:alyssa"))["vitals"]
    assert after == before


@pytest.mark.neo4j
def test_a_disengage_roll_must_be_made_this_turn(tables):
    age = tables["age"]
    _fight(age)
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    old = _roll(age)
    _w(solo_log.append, session_id=age["id"], kind="turn",
       data={"player": "I pull away.", "reply": None, "checks": []})
    before = _events(age)
    with pytest.raises(ValueError, match="before this turn"):
        _place(age, action="disengage", who="Alyssa", roll=old["id"])
    assert _events(age) == before
    _place(age, action="disengage", who="Alyssa", roll=_roll(age)["id"])
    assert _by_name(age)["Gate brute"]["engaged_with"] == []


@pytest.mark.neo4j
def test_a_disengage_breaks_only_the_movers_own_links(tables):
    age = tables["age"]
    _fight(age)
    _place(age, action="add", who="Mire hound", role="troop", range="nearby")
    _place(age, action="engage", who="Gate brute", target="Alyssa", intent="engage")
    _place(age, action="engage", who="Mire hound", target="Alyssa", intent="engage")
    _place(age, action="engage", who="Gate brute", target="Mire hound", intent="engage")
    _place(age, action="disengage", who="Gate brute", roll=_roll(age)["id"], intent="retreat")
    board = _by_name(age)
    assert board["Gate brute"]["engaged_with"] == []
    assert board["Gate brute"]["range"] == "nearby"
    assert board["Mire hound"]["engaged_with"] == ["Alyssa"]
    assert board["Mire hound"]["range"] == "engaged"
