"""The GM's foe tools in a solo turn, on the fake model and the test graph.

`add_foe` copies a stat block from the local bestiary cache into the battle; `foe_attack`
lets code roll a foe's attack and write the sheet; `hurt_foe` takes damage off a foe from a
logged roll. They are offered only where the system has foe rules and a board. A refusal
goes back as `{"error": ...}` and writes nothing. The cache here is invented.
"""

import json
import random

import pytest

from backend.agents import solo_gm
from backend.campaign import characters, foes, roles, solo_log
from backend.core.database import neo4j_session
from backend.model import fake
from backend.model.fake import Reply
from backend.system import thirteenth_age

AGE = "test-foe-tool-13a"
FIVE = "test-foe-tool-5e"
AT = "2026-12-09T00:00:00+00:00"

BRUTE = {
    "name": "Test Fen Brute", "level": 3, "role": "wrecker", "strength": "normal",
    "initiative": 5, "ac": 18, "pd": 16, "md": 12, "hp": 40,
    "attacks": [{"name": "Maul", "bonus": 7, "defense": "AC", "hit_damage": "2d6",
                 "triggers": [{"kind": "natural_at_least", "n": 16, "text": "It roars."}]}],
    "specials": ["Thick hide."], "nastier_specials": ["Fen stench."],
}


class Scripted(random.Random):
    def __init__(self, *values):
        super().__init__(0)
        self.values = list(values)

    def randint(self, a, b):
        return self.values.pop(0)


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
def sessions(tmp_path, monkeypatch):
    cache = tmp_path / "monsters.json"
    cache.write_text(json.dumps({"monsters": [BRUTE]}))
    monkeypatch.setattr(thirteenth_age, "BESTIARY", cache)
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


def _offered():
    return {tool.name for tool in fake.requests[-1].tools}


def _spy(seen):
    original = solo_gm.tools_for

    def spy(play):
        play.rng = Scripted(*seen.pop(0)) if seen and isinstance(seen[0], tuple) else play.rng
        tools = original(play)
        for tool in tools:
            if tool.name in ("add_foe", "foe_attack", "hurt_foe"):
                handler = tool.handler

                def recording(arguments, handler=handler):
                    out = handler(arguments)
                    seen.append(json.loads(out))
                    return out

                object.__setattr__(tool, "handler", recording)
        return tools

    return spy


START = ("escalation", {"action": "start"})
ADD = ("add_foe", {"monster": "test fen brute", "range": "nearby"})


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_foe_tools_are_offered_only_where_the_system_has_foes(sessions):
    await _turn(sessions["age"], "Look around.")
    assert {"add_foe", "foe_attack", "hurt_foe"} <= _offered()
    await _turn(sessions["five"], "Look around.")
    assert not {"add_foe", "foe_attack", "hurt_foe"} & _offered()


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_foe_from_the_cache_fights_and_code_rolls(sessions, monkeypatch):
    age = sessions["age"]
    seen: list = [(16, 3, 4)]
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    await _turn(age, "A brute!", START, ADD,
                ("foe_attack", {"foe": "Test Fen Brute", "attack": "Maul",
                                "target": "Alyssa"}))
    added, attacked = seen
    assert added["action"] == "add" and added["who"] == "Test Fen Brute"
    assert (attacked["natural"], attacked["hit"], attacked["damage"]) == (16, True, 7)
    assert attacked["fired"][0]["rider"] == "It roars."
    assert attacked["sheet_change"]["applied"]
    with neo4j_session() as s:
        sheet = s.execute_read(lambda tx: characters.one(tx, slug=AGE, pc=age["pc"]))["vitals"]
    assert sheet["hp_current"] == 26
    kinds = [e["kind"] for e in _events(age)]
    assert kinds.count("foe_attack") == 1 and kinds.count("sheet_change") == 1


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_hurting_a_foe_names_the_roll_behind_it(sessions, monkeypatch):
    age = sessions["age"]
    seen: list = []
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    await _turn(age, "A brute!", START, ADD)
    rolled = solo_gm.tray_roll(AGE, age["id"], "1d1+9", "my sword")
    await _turn(age, "I hit it.", ("hurt_foe", {"foe": "Test Fen Brute", "amount": 10,
                                                "roll": rolled["id"]}))
    assert seen[-1]["state"]["hp"] == 30
    with neo4j_session() as s:
        roster = s.execute_read(lambda tx: foes.roster(tx, session_id=age["id"]))
    assert roster[0]["state"]["hp"] == 30


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_refusals_go_back_as_errors_and_write_nothing(sessions, monkeypatch):
    age = sessions["age"]
    seen: list = []
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    await _turn(age, "A brute!", START, ADD)
    before = [e for e in _events(age) if e["kind"] != "turn"]
    seen.clear()
    await _turn(age, "Try them all.",
                ("add_foe", {"monster": "Made-up Dragon", "range": "nearby"}),
                ("foe_attack", {"foe": "Test Fen Brute", "attack": "Bite", "target": "Alyssa"}),
                ("foe_attack", {"foe": "Nobody", "attack": "Maul", "target": "Alyssa"}),
                ("hurt_foe", {"foe": "Test Fen Brute", "amount": 5, "roll": "nope"}))
    assert len(seen) == 4 and all("error" in s for s in seen), seen
    assert "Made-up Dragon" in seen[0]["error"]
    assert [e for e in _events(age) if e["kind"] != "turn"] == before


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_the_gm_is_told_each_foe_its_hit_points_and_attacks(sessions):
    age = sessions["age"]
    await _turn(age, "A brute!", START, ADD,
                ("add_foe", {"monster": "Test Fen Brute", "who": "Big brute",
                             "range": "far away", "extras": True}))
    await _turn(age, "And?")
    system = fake.requests[-1].system
    assert "Test Fen Brute: 40/40 HP" in system
    assert "Maul" in system and "Thick hide." in system
    assert "Fen stench." in system  # only Big brute has the nastier specials on
    assert system.count("Fen stench.") == 1


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_a_reply_quoting_the_foes_own_dice_passes_the_roll_check(sessions, monkeypatch):
    age = sessions["age"]
    seen: list = [(16, 3, 4)]
    monkeypatch.setattr(solo_gm, "tools_for", _spy(seen))
    out = await _turn(age, "A brute!", START, ADD,
                      ("foe_attack", {"foe": "Test Fen Brute", "attack": "Maul",
                                      "target": "Alyssa"}),
                      reply="The brute rolls a natural 16 [1d20+7 = 23] and hits for "
                            "[2d6 = 7].")
    assert [c for c in out["checks"] if c["check"] == "roll"] == []
