"""The solo GM is sent a bounded window of the conversation: the last
`solo_gm.MEMORY_TURNS` exchanges and the current message, in order, both in process
and after a restart (rebuilt from the saved log). The Lab's DM still sends only the
current message.
"""

import pytest

from backend.agents import solo_gm
from backend.agents.dm_agent import DMAgent
from backend.campaign import characters, roles, solo_log
from backend.core.database import neo4j_session
from backend.model import fake

SLUG = "test-solo-memory"
AT = "2026-12-08T00:00:00+00:00"


def _cleanup(s):
    s.run("MATCH (n) WHERE n.campaign = $slug DETACH DELETE n", {"slug": SLUG}).consume()
    s.run("MATCH (c:Campaign {slug:$slug}) DETACH DELETE c", {"slug": SLUG}).consume()


@pytest.fixture
def session():
    with neo4j_session() as s:
        _cleanup(s)
        s.run("CREATE (:Campaign {slug:$slug, name:'Memory', system:'13th-age-2e'})",
              {"slug": SLUG}).consume()
        s.execute_write(lambda tx: roles.seat(tx, slug=SLUG, reader="kira",
                                              role=roles.PLAYER))
        s.execute_write(lambda tx: characters.create(
            tx, slug=SLUG, player="kira", name="Alyssa", hp_max=20, by="kira", at=AT))
        held = s.execute_write(lambda tx: solo_log.start(
            tx, slug=SLUG, pc=f"hb:{SLUG}:alyssa", at=AT))
    solo_gm.forget_agents()
    yield held
    solo_gm.forget_agents()
    with neo4j_session() as s:
        _cleanup(s)


async def _play(held, turns):
    for n in range(turns):
        fake.script(f"reply {n}")
        await solo_gm.turn(SLUG, held["id"], f"player {n}")


def _window(last: int) -> list[str]:
    keep = range(last - solo_gm.MEMORY_TURNS, last)
    return [text for n in keep for text in (f"player {n}", f"reply {n}")]


def _sent() -> list[str]:
    return [m["content"] for m in fake.requests[-1].messages]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_after_more_than_the_window_only_the_last_exchanges_are_sent(session):
    turns = solo_gm.MEMORY_TURNS + 3
    await _play(session, turns)
    fake.script("now")
    await solo_gm.turn(SLUG, session["id"], "what now?")
    assert _sent() == [*_window(turns), "what now?"]


@pytest.mark.neo4j
@pytest.mark.asyncio
async def test_after_a_restart_the_window_comes_back_from_the_log(session):
    turns = solo_gm.MEMORY_TURNS + 3
    await _play(session, turns)
    solo_gm.forget_agents()
    fake.script("now")
    await solo_gm.turn(SLUG, session["id"], "what now?")
    assert _sent() == [*_window(turns), "what now?"]


@pytest.mark.asyncio
async def test_the_lab_dm_still_sends_only_the_current_message(monkeypatch):
    def no_graph(*_a, **_k):
        raise RuntimeError("no database in this test")

    monkeypatch.setattr("backend.agents.dm_agent.read_only_session", no_graph)

    class Canon:
        book, campaign = "cos", None

        def names_in(self, text):
            return []

    agent = DMAgent(canon=Canon())
    for n in range(3):
        fake.script(f"reply {n}")
        await agent.process_message(f"player {n}", use_canon=False)
    assert _sent() == ["player 2"]


@pytest.mark.neo4j
@pytest.mark.asyncio
@pytest.mark.parametrize("restart", [False, True])
async def test_failed_turn_roll_is_shown_once_even_after_restart(session, restart):
    from backend.model.text import UnknownTool

    sid = session["id"]
    fake.script(fake.Reply("", calls=(
        ("roll", {"expression": "1d6", "reason": "bridge fall"}),
        ("unavailable", {}),
    )))
    with pytest.raises(UnknownTool):
        await solo_gm.turn(SLUG, sid, "I jump.")
    if restart:
        solo_gm.forget_agents()
    with neo4j_session() as s:
        rolled = solo_log.events(s, session_id=sid)[-1]
    await solo_gm.turn(SLUG, sid, "What happened?")
    prompt = fake.requests[-1].system
    assert prompt.count(rolled["id"]) == 1
    assert "bridge fall" in prompt and f"1d6 = {rolled['total']}" in prompt
    await solo_gm.turn(SLUG, sid, "Next.")
    assert rolled["id"] not in fake.requests[-1].system


def test_recovery_distinguishes_applied_damage_from_unspent_rolls():
    events = [
        {"kind": "turn", "reply": ""},
        {"kind": "foe_attack", "id": "a1", "foe": "Imp", "attack": "Claw",
         "natural": 10, "total": 14, "hit": True, "damage": 3},
        {"kind": "sheet_change", "source": "a1", "status": "applied",
         "fields": {"hp": {"from": 8, "to": 5}}},
        {"kind": "foe", "action": "hurt", "roll": "r1", "who": "Imp", "amount": 4},
        {"kind": "roll", "who": "tray"},
        {"kind": "turn", "reply": "3", "local_command": True},
    ]
    summary = solo_gm.interrupted_actions(events)
    assert len(summary) == 3
    assert "Imp" in summary[0] and "14" in summary[0]
    assert "applied" in summary[1] and "a1" in summary[1]
    assert "r1" in summary[2] and "4" in summary[2]
    assert not solo_gm.interrupted_actions([*events, {"kind": "turn", "reply": "Done"}])
