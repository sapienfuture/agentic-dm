"""The GM's `position` tool in a solo turn, on the fake model and the test graph.

It is offered only where the campaign's system declares positioning. Its moves land in
the log; a refusal goes back to the model as `{"error": ...}` and writes nothing. The GM
is told the board, and a line of guidance for each role on it, on every call, and after a
restart the board comes back from the log alone.
"""

import json

import pytest

from backend.agents import solo_gm
from backend.campaign import battle, characters, roles, solo_log
from backend.core.database import neo4j_session
from backend.model import fake
from backend.model.fake import Reply
from backend.system import get_position_system

AGE = "test-position-tool-13a"
FIVE = "test-position-tool-5e"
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
def sessions():
    fake.reset()
    with neo4j_session() as s:
        out = {"age": _table(s, AGE, "13th-age-2e"), "five": _table(s, FIVE, None)}
    solo_gm.forget_agents()
    yield out
    solo_gm.forget_agents()
    fake.reset()
    with neo4j_session() as s:
        for slug in (AGE, FIVE):
            _cleanup(s, slug)


async def _turn(session, text, *calls, reply="The fight goes on."):
    fake.script(Reply(reply, calls=tuple(calls)))
    return await solo_gm.turn(session["campaign"], session["id"], text)


def _events(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: solo_log.events(tx, session_id=session["id"]))


def _board(session):
    with neo4j_session() as s:
        return s.execute_read(lambda tx: battle.board(tx, session_id=session["id"]))


def _offered():
    return {tool.name for tool in fake.requests[-1].tools}


def _spy(seen):
    original = solo_gm.tools_for

    def spy(play):
        tools = original(play)
        for tool in tools:
            if tool.name == "position":
                def recording(arguments, handler=tool.handler):
                    out = handler(arguments)
                    seen.append(json.loads(out))
                    return out

                object.__setattr__(tool, "handler", recording)
        return tools

    return spy


ADD_BRUTE = ("position", {"action": "add", "who": "Gate brute", "role": "blocker",
                          "range": "nearby"})
ADD_ARCHER = ("position", {"action": "add", "who": "Ash archer", "role": "archer",
                           "range": "far away"})


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_position_is_offered_only_where_the_system_declares_positioning(sessions):
    await _turn(sessions["age"], "Look around.")
    assert "position" in _offered()
    tool = next(t for t in fake.requests[-1].tools if t.name == "position")
    schema = tool.schema["properties"]
    age = get_position_system("13th-age-2e")
    assert schema["range"]["enum"] == list(age.POSITIONING.ranges)
    assert schema["role"]["enum"] == list(age.ROLES)
    assert schema["intent"]["enum"] == list(age.INTENTS)
    await _turn(sessions["five"], "Look around.")
    assert "position" not in _offered()


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_tool_engages_disengages_and_moves_in_the_log(sessions, monkeypatch):
    age = sessions["age"]
    seen: list[dict] = []
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}), ADD_BRUTE, ADD_ARCHER)
    await _turn(age, "I charge the archer.", ("position", {
        "action": "engage", "who": "Gate brute", "target": "Alyssa", "intent": "intercept"}))
    # The turn takes the next seq and its roll the one after: the disengage names it.
    roll_id = f"{age['id']}#{max(e['seq'] for e in _events(age)) + 2}"
    out = await _turn(age, "I pull away.",
                      ("roll", {"expression": "1d20", "reason": "disengage"}),
                      ("position", {"action": "disengage", "who": "Alyssa", "roll": roll_id}),
                      ("position", {"action": "move", "who": "Ash archer", "range": "nearby",
                                    "intent": "engage"}))
    assert out["events"][1]["id"] == roll_id
    assert all("error" not in s for s in seen), seen
    board = {c["name"]: c for c in out["board"]}
    assert board["Gate brute"]["range"] == "nearby"
    assert board["Gate brute"]["engaged_with"] == []
    assert board["Ash archer"]["range"] == "nearby"
    assert [e["action"] for e in _events(age) if e["kind"] == "position"] == [
        "add", "add", "engage", "disengage", "move"]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_refusals_go_back_as_errors_and_write_nothing(sessions, monkeypatch):
    age = sessions["age"]
    seen: list[dict] = []
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}), ADD_BRUTE)
    await _turn(age, "Grr.", ("position", {
        "action": "engage", "who": "Gate brute", "target": "Alyssa", "intent": "engage"}))
    before = [e for e in _events(age) if e["kind"] != "turn"]
    seen.clear()
    await _turn(age, "Try them all.",
                ("position", {"action": "move", "who": "Gate brute", "range": "close",
                              "intent": "retreat"}),
                ("position", {"action": "disengage", "who": "Alyssa"}),
                ("position", {"action": "move", "who": "Nobody", "range": "nearby",
                              "intent": "retreat"}),
                ("position", {"action": "hold", "who": "Gate brute"}),
                ("position", {"action": "add", "who": "Bog hag", "role": "sniper",
                              "range": "nearby"}))
    assert len(seen) == 5 and all("error" in s for s in seen), seen
    assert [e for e in _events(age) if e["kind"] != "turn"] == before


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_gm_is_told_the_board_and_each_roles_line(sessions):
    age = sessions["age"]
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}), ADD_BRUTE, ADD_ARCHER)
    await _turn(age, "Grr.", ("position", {
        "action": "engage", "who": "Gate brute", "target": "Alyssa", "intent": "engage"}))
    await _turn(age, "And?")
    system = fake.requests[-1].system
    roles_ = get_position_system("13th-age-2e").ROLES
    assert "Gate brute (blocker, foe): engaged with Alyssa" in system
    assert "Ash archer (archer, foe): far away" in system
    assert roles_["blocker"] in system and roles_["archer"] in system
    assert roles_["wrecker"] not in system  # only the roles on the board


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_restart_mid_battle_brings_back_the_same_board(sessions):
    age = sessions["age"]
    await _turn(age, "Goblins!", ("escalation", {"action": "start"}), ADD_BRUTE, ADD_ARCHER,
                ("position", {"action": "add", "who": "Reed archer", "role": "archer",
                              "range": "far away"}))
    await _turn(age, "Grr.", ("position", {
        "action": "engage", "who": "Gate brute", "target": "Alyssa", "intent": "intercept"}),
        ("position", {"action": "move", "who": "Reed archer", "range": "nearby",
                      "intent": "hold back"}))
    await _turn(age, "Hm.")
    before = _board(age)
    briefing_before = fake.requests[-1].system
    solo_gm.forget_agents()  # as a restart does
    out = await _turn(age, "Where is everyone?")
    assert out["board"] == before
    assert _board(age) == before
    shown = [line for line in fake.requests[-1].system.splitlines() if "(" in line and
             "foe)" in line]
    assert shown and all(line in briefing_before for line in shown)
    assert {(c["name"], c["range"], tuple(c["engaged_with"])) for c in before} == {
        ("Gate brute", "engaged", ("Alyssa",)), ("Ash archer", "far away", ()),
        ("Reed archer", "nearby", ())}


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_5e_turn_reports_no_board(sessions):
    out = await _turn(sessions["five"], "Look around.")
    assert out["board"] is None
