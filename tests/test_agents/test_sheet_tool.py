"""The GM's play tools in a solo turn, on the fake model backend and the test graph.

`change_sheet` moves the stored sheet (the only record of HP); a refused change goes back
to the model as an error and moves neither the sheet nor the log. Every roll the GM
makes is a roll event. The escalation die is offered only where the system has one.
"""

import json

import pytest

from backend.agents import solo_gm
from backend.campaign import characters, roles, solo_log
from backend.core.database import neo4j_session
from backend.model import fake
from backend.model.fake import Reply

AGE = "test-gm-tools-13a"
FIVE = "test-gm-tools-5e"
AT = "2026-12-08T00:00:00+00:00"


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
    return s.execute_write(lambda tx: solo_log.start(
        tx, slug=slug, pc=f"hb:{slug}:alyssa", at=AT))


@pytest.fixture
def sessions():
    with neo4j_session() as s:
        age = _table(s, AGE, "13th-age-2e")
        five = _table(s, FIVE, None)
    solo_gm.forget_agents()
    yield {"age": age, "five": five}
    solo_gm.forget_agents()
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)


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


async def _turn(session, text, *calls, reply="The fight goes on."):
    fake.script(Reply(reply, calls=tuple(calls)))
    return await solo_gm.turn(session["campaign"], session["id"], text)


def _offered():
    return {tool.name for tool in fake.requests[-1].tools}


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_change_sheet_moves_the_stored_sheet(sessions):
    age = sessions["age"]
    out = await _turn(age, "The goblin swings at me.", ("change_sheet", {
        "pc": "Alyssa", "changes": [{"field": "hp_current", "delta": -5}],
        "why": "goblin's spear"}))
    assert _sheet()["hp_current"] == 28
    turn = out["turn"]
    assert [(e["field"], e["by"], e["why"]) for e in _sheet_log()] == [
        ("hp_current", "gm", turn["id"])]
    kinds = [e["kind"] for e in out["events"]]
    assert kinds == ["turn", "sheet_change"]
    change = out["events"][1]
    assert change["status"] == "applied" and change["reason"] == "goblin's spear"
    assert turn["player"] == "The goblin swings at me."
    assert turn["reply"] == "The fight goes on."


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_refused_change_goes_back_as_an_error_and_moves_nothing(sessions):
    age = sessions["age"]
    seen = []
    original = solo_gm.tools_for

    def spy(play):
        tools = original(play)
        for tool in tools:
            if tool.name == "change_sheet":
                handler = tool.handler

                def recording(arguments, handler=handler):
                    out = handler(arguments)
                    seen.append(json.loads(out))
                    return out

                object.__setattr__(tool, "handler", recording)
        return tools

    solo_gm.tools_for = spy
    try:
        await _turn(age, "I fail my save.", ("change_sheet", {
            "pc": "Alyssa", "changes": [{"field": "saves_fail", "value": 1}],
            "why": "a 5e field"}))
    finally:
        solo_gm.tools_for = original
    assert "error" in seen[0] and "saves_fail" in seen[0]["error"]
    assert _sheet()["hp_current"] == 33
    assert _sheet_log() == []
    assert [e["kind"] for e in _events(age)] == ["turn"]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_another_character_is_refused(sessions):
    age = sessions["age"]
    await _turn(age, "Hit Bob.", ("change_sheet", {
        "pc": "Bob", "changes": [{"field": "hp_current", "delta": -1}], "why": "x"}))
    assert _sheet()["hp_current"] == 33
    assert [e["kind"] for e in _events(age)] == ["turn"]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_every_gm_roll_in_a_turn_is_a_roll_event(sessions):
    age = sessions["age"]
    out = await _turn(
        age, "I attack the goblin.",
        ("roll", {"expression": "1d20+5", "reason": "Alyssa's attack"}),
        ("roll", {"expression": "1d8", "modifier": 2, "reason": "damage"}),
    )
    rolls = [e for e in out["events"] if e["kind"] == "roll"]
    assert len(rolls) == 2
    first, second = rolls
    assert first["who"] == "gm" and first["reason"] == "Alyssa's attack"
    assert first["expression"] == "1d20+5" and first["modifier"] == 5
    assert len(first["dice"]) == 1 and 1 <= first["dice"][0]["value"] <= 20
    assert first["total"] == first["dice"][0]["value"] + 5
    assert second["modifier"] == 2
    assert [e["kind"] for e in _events(age)] == ["turn", "roll", "roll"]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_typed_roll_in_a_turn_is_a_roll_event(sessions):
    age = sessions["age"]
    out = await solo_gm.turn(AGE, age["id"], "roll 2d6+1")
    rolls = [e for e in out["events"] if e["kind"] == "roll"]
    assert len(rolls) == 1 and rolls[0]["who"] == "tray"
    assert rolls[0]["total"] == sum(d["value"] for d in rolls[0]["dice"]) + 1


@pytest.mark.neo4j
def test_a_tray_roll_is_a_roll_event(sessions):
    age = sessions["age"]
    event = solo_gm.tray_roll(AGE, age["id"], "1d20+2", "icon roll")
    assert event["kind"] == "roll" and event["who"] == "tray"
    assert event["reason"] == "icon roll"
    assert _events(age)[0]["id"] == event["id"]
    with pytest.raises(ValueError):
        solo_gm.tray_roll(AGE, age["id"], "banana", "")
    assert len(_events(age)) == 1


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_roll_can_be_the_reason_for_a_change(sessions):
    age = sessions["age"]
    out = await _turn(age, "Ouch.", ("roll", {"expression": "1d6", "reason": "dmg"}))
    roll_id = out["events"][1]["id"]
    await _turn(age, "Apply it.", ("change_sheet", {
        "pc": "Alyssa", "changes": [{"field": "hp_current", "delta": -1}],
        "why": "the d6", "roll": roll_id}))
    assert _sheet_log()[0]["why"] == roll_id


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_escalation_tool_is_offered_only_where_the_system_has_one(sessions):
    await _turn(sessions["age"], "Look around.")
    assert {"change_sheet", "escalation", "roll"} <= _offered()
    await _turn(sessions["five"], "Look around.")
    assert "change_sheet" in _offered()
    assert "escalation" not in _offered()


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_escalation_tool_runs_a_battle_in_the_log(sessions):
    age = sessions["age"]
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}))
    await _turn(age, "Next round.", ("escalation", {"action": "advance"}))
    out = await _turn(age, "Done.", ("escalation", {"action": "end"}))
    kinds = [e["kind"] for e in _events(age) if e["kind"] != "turn"]
    assert kinds == ["battle_start", "round", "round", "battle_end"]
    rounds = [e for e in _events(age) if e["kind"] == "round"]
    assert [(r["round"], r["escalation"]) for r in rounds] == [(1, 0), (2, 1)]
    assert out["battle"] is None


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_gm_is_told_the_sheet_and_the_battle(sessions):
    age = sessions["age"]
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}))
    await _turn(age, "Next.", ("escalation", {"action": "advance"}))
    await _turn(age, "And?")
    system = fake.requests[-1].system
    assert "Alyssa" in system and "33" in system
    assert "escalation die: 1" in system.lower()


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_damage_call_to_zero_is_proposed_not_written(sessions):
    age = sessions["age"]
    out = await _turn(age, "The ogre hits.", ("change_sheet", {
        "pc": "Alyssa", "changes": [{"field": "hp_current", "delta": -40}],
        "why": "ogre club"}))
    assert _sheet()["hp_current"] == 33
    assert out["events"][1]["status"] == "proposed"
    assert out["pending"][0]["id"] == out["events"][1]["id"]


def _recording_change_sheet(seen):
    """`solo_gm.tools_for`, with change_sheet's replies to the GM kept in `seen`."""
    original = solo_gm.tools_for

    def spy(play):
        tools = original(play)
        for tool in tools:
            if tool.name == "change_sheet":
                def recording(arguments, handler=tool.handler):
                    out = handler(arguments)
                    seen.append(json.loads(out))
                    return out

                object.__setattr__(tool, "handler", recording)
        return tools

    return spy


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_gm_is_told_a_death_change_waits_for_the_players_ok(sessions, monkeypatch):
    seen = []
    monkeypatch.setattr(solo_gm, "tools_for", _recording_change_sheet(seen))
    await _turn(sessions["age"], "The ogre hits.", ("change_sheet", {
        "pc": "Alyssa", "changes": [{"field": "hp_current", "delta": -40}],
        "why": "ogre club"}))
    assert "applied" not in seen[0]
    assert seen[0]["proposed"] and seen[0]["waits_for_ok"]
    assert _sheet()["hp_current"] == 33
