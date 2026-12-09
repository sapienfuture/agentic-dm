"""The solo play log: events in order, sheet changes that wait for the player's OK, undo.

A GM change applies at once unless the system says it needs an OK (0 HP or below, or
death); then it waits as a proposal until accepted, and a rejection leaves the sheet
as it was for good. Every applied change can be undone once, unless a later change to
the same field is in the way.
"""

import pytest

from backend.campaign import characters, roles, solo_changes, solo_log, store
from backend.core.database import neo4j_session

AGE = "test-solo-13a"
FIVE = "test-solo-5e"
AT = "2026-12-08T00:00:00+00:00"


def _cleanup(s, slug):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": slug}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": slug}).consume()


@pytest.fixture
def play():
    """A 13th Age table with Alyssa (33 HP) and an open solo session."""
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)
        s.run("CREATE (:Campaign {slug:$slug, name:'Age', system:'13th-age-2e'})",
              {"slug": AGE}).consume()
        s.run("CREATE (:Campaign {slug:$slug, name:'Five'})", {"slug": FIVE}).consume()
        for slug in (AGE, FIVE):
            s.execute_write(lambda tx, slug=slug: roles.seat(
                tx, slug=slug, reader="kira", role=roles.PLAYER))
            s.execute_write(lambda tx, slug=slug: characters.create(
                tx, slug=slug, player="kira", name="Alyssa", hp_max=33, by="kira", at=AT))
        session = s.execute_write(lambda tx: solo_log.start(
            tx, slug=AGE, pc=f"hb:{AGE}:alyssa", at=AT))
    yield session
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)


def _w(fn, **kw):
    with neo4j_session() as s:
        return s.execute_write(lambda tx: fn(tx, at=AT, **kw))


def _sheet(slug=AGE):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: characters.one(
            tx, slug=slug, pc=f"hb:{slug}:alyssa"))["vitals"]


def _sheet_log(slug=AGE):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: characters.change_log(
            tx, slug=slug, pc=f"hb:{slug}:alyssa"))


def _events(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_log.events(tx, session_id=session["id"]))


def _change(session, changes, reason="a hit", source=None):
    return _w(solo_changes.change, session_id=session["id"], changes=changes,
              reason=reason, source=source or f"{session['id']}#turn")


# --- the store --------------------------------------------------------------------


@pytest.mark.neo4j
def test_events_come_back_in_the_order_they_were_written(play):
    for kind in ("turn", "roll", "battle_start", "round", "battle_end"):
        _w(solo_log.append, session_id=play["id"], kind=kind, data={"k": kind})
    events = _events(play)
    assert [e["kind"] for e in events] == ["turn", "roll", "battle_start", "round",
                                          "battle_end"]
    assert [e["seq"] for e in events] == [1, 2, 3, 4, 5]
    assert len({e["id"] for e in events}) == 5
    assert events[0]["k"] == "turn"


@pytest.mark.neo4j
def test_an_unknown_kind_is_refused(play):
    with pytest.raises(ValueError, match="kind"):
        _w(solo_log.append, session_id=play["id"], kind="gossip", data={})
    assert _events(play) == []


@pytest.mark.neo4j
def test_starting_again_resumes_the_open_session_unless_fresh(play):
    again = _w(solo_log.start, slug=AGE, pc=play["pc"])
    assert again["id"] == play["id"]
    fresh = _w(solo_log.start, slug=AGE, pc=play["pc"], fresh=True)
    assert fresh["id"] != play["id"]
    assert _w(solo_log.start, slug=AGE, pc=play["pc"])["id"] == fresh["id"]


@pytest.mark.neo4j
def test_a_session_needs_a_character_at_that_table(play):
    with pytest.raises(ValueError, match="no character"):
        _w(solo_log.start, slug=AGE, pc=f"hb:{AGE}:nobody")


@pytest.mark.neo4j
def test_a_finished_turn_keeps_its_place_and_gains_the_reply(play):
    turn = _w(solo_log.append, session_id=play["id"], kind="turn",
              data={"player": "I open the door.", "reply": None})
    _w(solo_log.append, session_id=play["id"], kind="roll", data={"total": 12})
    _w(solo_log.finish_turn, event_id=turn["id"], reply="It creaks.", checks=[])
    events = _events(play)
    assert [e["kind"] for e in events] == ["turn", "roll"]
    assert events[0]["reply"] == "It creaks." and events[0]["checks"] == []


@pytest.mark.neo4j
def test_delete_campaign_sweeps_the_solo_log(play):
    _w(solo_log.append, session_id=play["id"], kind="roll", data={"total": 3})
    with neo4j_session() as s:
        s.execute_write(lambda tx: store.delete_campaign(tx, AGE))
        left = s.run("MATCH (n) WHERE (n:SoloSession OR n:SoloEvent) AND n.campaign = $slug "
                     "RETURN count(n) AS n", {"slug": AGE}).single()["n"]
    assert left == 0


# --- sheet changes ------------------------------------------------------------------


@pytest.mark.neo4j
def test_ordinary_damage_writes_right_away_and_is_logged_once(play):
    event = _change(play, [{"field": "hp_current", "delta": -7}])
    assert event["status"] == "applied"
    assert event["fields"] == {"hp_current": {"from": 33, "to": 26}}
    assert _sheet()["hp_current"] == 26
    log = _sheet_log()
    assert [(e["field"], e["by"], e["why"]) for e in log] == [
        ("hp_current", "gm", f"{play['id']}#turn")]
    assert [e["kind"] for e in _events(play)] == ["sheet_change"]


@pytest.mark.neo4j
def test_a_field_the_system_lacks_is_refused_and_nothing_moves(play):
    with pytest.raises(ValueError, match="saves_fail"):
        _change(play, [{"field": "hp_current", "delta": -3},
                       {"field": "saves_fail", "value": 1}])
    assert _sheet()["hp_current"] == 33
    assert _sheet_log() == []
    assert _events(play) == []


@pytest.mark.neo4j
def test_a_field_not_changed_in_play_is_refused(play):
    with pytest.raises(ValueError, match="one_unique_thing"):
        _change(play, [{"field": "one_unique_thing", "value": "I am a dragon"}])
    assert _sheet()["one_unique_thing"] == ""
    assert _events(play) == []


@pytest.mark.neo4j
def test_a_value_out_of_range_is_refused(play):
    with pytest.raises(ValueError):
        _change(play, [{"field": "recoveries", "delta": -20}])
    assert _sheet()["recoveries"] == 8
    assert _events(play) == []


@pytest.mark.neo4j
def test_conditions_are_added_and_removed_by_name(play):
    _change(play, [{"field": "conditions", "add": ["dazed", "stuck"]}])
    _change(play, [{"field": "conditions", "remove": ["dazed"]}])
    assert _sheet()["conditions"] == ["stuck"]


@pytest.mark.neo4j
def test_damage_to_zero_waits_for_an_ok_and_accept_writes_it(play):
    event = _change(play, [{"field": "hp_current", "delta": -33}], reason="ogre club")
    assert event["status"] == "proposed"
    assert "0" in event["needs_ok"]
    assert _sheet()["hp_current"] == 33
    assert _sheet_log() == []
    accepted = _w(solo_changes.accept, session_id=play["id"], change_id=event["id"])
    assert accepted["status"] == "applied" and accepted["change"] == event["id"]
    assert _sheet()["hp_current"] == 0
    assert [e["status"] for e in _events(play)] == ["proposed", "applied"]


@pytest.mark.neo4j
def test_a_rejected_proposal_leaves_the_sheet_for_good(play):
    event = _change(play, [{"field": "hp_current", "value": -5}])
    rejected = _w(solo_changes.reject, session_id=play["id"], change_id=event["id"])
    assert rejected["status"] == "rejected"
    assert _sheet()["hp_current"] == 33
    with pytest.raises(solo_changes.Conflict, match="rejected"):
        _w(solo_changes.accept, session_id=play["id"], change_id=event["id"])
    assert _sheet()["hp_current"] == 33 and _sheet_log() == []


@pytest.mark.neo4j
def test_only_a_waiting_proposal_can_be_rejected(play):
    applied = _change(play, [{"field": "hp_current", "delta": -3}])
    with pytest.raises(solo_changes.Conflict, match="applied"):
        _w(solo_changes.reject, session_id=play["id"], change_id=applied["id"])
    proposal = _change(play, [{"field": "hp_current", "value": 0}])
    _w(solo_changes.reject, session_id=play["id"], change_id=proposal["id"])
    with pytest.raises(solo_changes.Conflict, match="rejected"):
        _w(solo_changes.reject, session_id=play["id"], change_id=proposal["id"])
    assert [e["status"] for e in _events(play)] == ["applied", "proposed", "rejected"]

@pytest.mark.neo4j
def test_a_fifth_skull_waits_for_an_ok(play):
    _change(play, [{"field": "skulls", "value": 4}])
    event = _change(play, [{"field": "skulls", "delta": 1}])
    assert event["status"] == "proposed"
    assert _sheet()["skulls"] == 4


@pytest.mark.neo4j
def test_a_stale_proposal_is_refused_on_accept(play):
    proposal = _change(play, [{"field": "hp_current", "delta": -40}])
    later = _change(play, [{"field": "hp_current", "delta": -3}])
    with pytest.raises(solo_changes.Conflict, match=later["id"]):
        _w(solo_changes.accept, session_id=play["id"], change_id=proposal["id"])
    assert _sheet()["hp_current"] == 30


@pytest.mark.neo4j
def test_undo_restores_the_earlier_value_logs_it_and_refuses_a_second_time(play):
    event = _change(play, [{"field": "hp_current", "delta": -7}])
    undone = _w(solo_changes.undo, session_id=play["id"], change_id=event["id"])
    assert undone["status"] == "undone" and undone["change"] == event["id"]
    assert undone["fields"] == {"hp_current": {"from": 26, "to": 33}}
    assert _sheet()["hp_current"] == 33
    assert _sheet_log()[0]["why"] == f"undo:{event['id']}"
    with pytest.raises(solo_changes.Conflict, match=undone["id"]):
        _w(solo_changes.undo, session_id=play["id"], change_id=event["id"])
    assert _sheet()["hp_current"] == 33


@pytest.mark.neo4j
def test_undo_is_refused_when_a_later_change_overwrote_the_field(play):
    first = _change(play, [{"field": "hp_current", "delta": -7}])
    second = _change(play, [{"field": "hp_current", "delta": -2}])
    with pytest.raises(solo_changes.Conflict, match=second["id"]):
        _w(solo_changes.undo, session_id=play["id"], change_id=first["id"])
    assert _sheet()["hp_current"] == 24


@pytest.mark.neo4j
def test_undo_is_refused_when_the_table_edited_the_field_since(play):
    first = _change(play, [{"field": "hp_current", "delta": -7}])
    with neo4j_session() as s:
        s.execute_write(lambda tx: characters.write_state(
            tx, slug=AGE, pc=play["pc"], fields={"hp_current": 20}, by="kira", at=AT))
    with pytest.raises(solo_changes.Conflict, match="kira"):
        _w(solo_changes.undo, session_id=play["id"], change_id=first["id"])
    assert _sheet()["hp_current"] == 20


@pytest.mark.neo4j
def test_a_proposal_cannot_be_undone(play):
    proposal = _change(play, [{"field": "hp_current", "value": 0}])
    with pytest.raises(solo_changes.Conflict, match="proposed"):
        _w(solo_changes.undo, session_id=play["id"], change_id=proposal["id"])


@pytest.mark.neo4j
def test_a_change_id_from_another_session_is_unknown(play):
    other = _w(solo_log.start, slug=AGE, pc=play["pc"], fresh=True)
    event = _change(play, [{"field": "hp_current", "delta": -1}])
    with pytest.raises(LookupError):
        _w(solo_changes.undo, session_id=other["id"], change_id=event["id"])


# --- the escalation die ------------------------------------------------------------------


def _escalate(session, action, **kw):
    return _w(solo_log.escalate, session_id=session["id"], action=action, **kw)


@pytest.mark.neo4j
def test_the_die_starts_at_zero_and_rises_by_the_declared_step_to_the_cap(play):
    start = _escalate(play, "start")
    assert start["kind"] == "round" and start["round"] == 1 and start["escalation"] == 0
    values = [_escalate(play, "advance")["escalation"] for _ in range(8)]
    assert values == [1, 2, 3, 4, 5, 6, 6, 6]
    battle = _w_read_battle(play)
    assert battle == {"round": 9, "escalation": 6}
    end = _escalate(play, "end")
    assert end["kind"] == "battle_end" and end["rounds"] == 9
    assert _w_read_battle(play) is None
    kinds = [e["kind"] for e in _events(play)]
    assert kinds[0] == "battle_start" and kinds[-1] == "battle_end"


def _w_read_battle(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_log.battle(tx, session_id=session["id"]))


@pytest.mark.neo4j
def test_a_held_round_keeps_the_die_where_it_is(play):
    _escalate(play, "start")
    _escalate(play, "advance")
    held = _escalate(play, "advance", hold=True)
    assert held["round"] == 3 and held["escalation"] == 1


@pytest.mark.neo4j
def test_battle_actions_out_of_order_are_refused(play):
    with pytest.raises(ValueError, match="no battle"):
        _escalate(play, "advance")
    with pytest.raises(ValueError, match="no battle"):
        _escalate(play, "end")
    _escalate(play, "start")
    with pytest.raises(ValueError, match="already"):
        _escalate(play, "start")


@pytest.mark.neo4j
def test_a_system_without_an_escalation_die_refuses_it():
    with neo4j_session() as s:
        _cleanup(s, FIVE)
        s.run("CREATE (:Campaign {slug:$slug, name:'Five'})", {"slug": FIVE}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=FIVE, reader="kira",
                                              role=roles.PLAYER))
        s.execute_write(lambda tx: characters.create(
            tx, slug=FIVE, player="kira", name="Alyssa", hp_max=12, by="kira", at=AT))
        five = s.execute_write(lambda tx: solo_log.start(
            tx, slug=FIVE, pc=f"hb:{FIVE}:alyssa", at=AT))
    try:
        with pytest.raises(ValueError, match="escalation"):
            _escalate(five, "start")
    finally:
        with neo4j_session() as s:
            _cleanup(s, FIVE)


@pytest.mark.neo4j
def test_a_padded_death_word_is_proposed_not_written(play):
    event = _change(play, [{"field": "conditions", "add": ["dead "]}])
    assert event["status"] == "proposed"
    assert _sheet()["conditions"] == []
    _change(play, [{"field": "conditions", "add": ["dazed"]}])
    _change(play, [{"field": "conditions", "remove": [" Dazed "]}])
    assert _sheet()["conditions"] == []


@pytest.mark.neo4j
def test_a_second_accept_is_refused_and_logs_nothing(play):
    event = _change(play, [{"field": "hp_current", "value": 0}])
    _w(solo_changes.accept, session_id=play["id"], change_id=event["id"])
    with pytest.raises(solo_changes.Conflict, match="applied"):
        _w(solo_changes.accept, session_id=play["id"], change_id=event["id"])
    assert [e["status"] for e in _events(play)] == ["proposed", "applied"]


@pytest.mark.neo4j
def test_accepts_and_undos_at_the_same_moment_take_effect_once(play):
    from concurrent.futures import ThreadPoolExecutor

    proposal = _change(play, [{"field": "hp_current", "value": 0}])
    applied = _change(play, [{"field": "temp", "value": 5}])

    def attempt(fn, change_id):
        try:
            _w(fn, session_id=play["id"], change_id=change_id)
            return "ok"
        except solo_changes.Conflict:
            return "refused"

    with ThreadPoolExecutor(max_workers=8) as pool:
        accepts = list(pool.map(lambda _: attempt(solo_changes.accept, proposal["id"]),
                                range(4)))
        undos = list(pool.map(lambda _: attempt(solo_changes.undo, applied["id"]), range(4)))
    assert sorted(accepts) == ["ok", "refused", "refused", "refused"]
    assert sorted(undos) == ["ok", "refused", "refused", "refused"]
    statuses = [e["status"] for e in _events(play)]
    assert statuses.count("applied") == 2 and statuses.count("undone") == 1
    assert _sheet()["hp_current"] == 0 and _sheet()["temp"] == 0


@pytest.mark.neo4j
def test_a_refused_accept_names_the_change_that_moved_the_field_not_a_rejection(play):
    first = _change(play, [{"field": "hp_current", "value": 0}])
    mover = _change(play, [{"field": "hp_current", "value": 30}])
    second = _change(play, [{"field": "hp_current", "value": -5}])
    rejected = _w(solo_changes.reject, session_id=play["id"], change_id=second["id"])
    with pytest.raises(solo_changes.Conflict) as refused:
        _w(solo_changes.accept, session_id=play["id"], change_id=first["id"])
    assert mover["id"] in str(refused.value)
    assert rejected["id"] not in str(refused.value)


@pytest.mark.neo4j
def test_an_accepted_blocker_is_named_by_its_change_id(play):
    first = _change(play, [{"field": "hp_current", "delta": -3}])
    proposal = _change(play, [{"field": "hp_current", "value": 0}])
    accepted = _w(solo_changes.accept, session_id=play["id"], change_id=proposal["id"])
    with pytest.raises(solo_changes.Conflict) as refused:
        _w(solo_changes.undo, session_id=play["id"], change_id=first["id"])
    assert f"change {proposal['id']}" in str(refused.value)
    assert accepted["id"] not in str(refused.value)



@pytest.mark.neo4j
def test_a_finished_turn_keeps_its_checked_quotes(play):
    """The book's own words for each quote the checks verified ride on the turn,
    so the screen draws the book from the server's slice, never the model's."""
    turn = _w(solo_log.append, session_id=play["id"], kind="turn",
              data={"player": "I ask", "reply": None, "checks": []})
    quotes = [{"cite": ["x:rules/a"], "quote": "Speed is 0", "slice": "Speed is 0"}]
    _w(solo_log.finish_turn, event_id=turn["id"], reply='"Speed is 0" [x:rules/a]',
       checks=[], quotes=quotes)
    (event,) = _events(play)
    assert event["quotes"] == quotes
