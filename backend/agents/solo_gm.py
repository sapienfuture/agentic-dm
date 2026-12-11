"""The GM of a solo session: one agent per session, rebuilt from the saved log.

A turn is logged before the model answers, so its rolls and sheet changes follow it in
the log and can name it as their reason; the reply is filled in once the checks have
run. Agents live in process memory only as a cache: after a restart the next turn
rebuilds the agent with the recent turns from the log as its conversation.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from functools import partial

from backend.agents import foe_tool
from backend.agents.dm_agent import DMAgent
from backend.agents.sheet_tool import Play, log_roll, now_iso, record_roll, tools_for
from backend.campaign import characters, foes, solo_changes, solo_log
from backend.campaign.battle import board as battle_board
from backend.campaign.battle import describe as battle_describe
from backend.campaign.overlay import CampaignRetriever
from backend.core.database import neo4j_session, read_only_session
from backend.system import FoeSystem, PositionSystem, get_system

#: Finished turns the GM is sent as conversation, beside the sheet and the battle.
MEMORY_TURNS = 8

_AGENTS: dict[str, tuple[DMAgent, Play]] = {}
_LOCKS: dict[str, asyncio.Lock] = {}


def forget_agents() -> None:
    """Drop every in-process agent, as a restart does."""
    _AGENTS.clear()


def _read(fn: Callable, **kw):
    with read_only_session() as session:
        return fn(session, **kw)


def _write(fn: Callable, **kw):
    with neo4j_session() as session:
        return session.execute_write(lambda tx: fn(tx, at=now_iso(), **kw))


def held(slug: str, session_id: str) -> dict:
    """The session, refused unless it belongs to `slug`."""
    found = _read(solo_log.session, session_id=session_id)
    if found is None or found["campaign"] != slug:
        raise LookupError(f"no solo session {session_id!r} at table {slug!r}")
    return found


def _play(found: dict) -> Play:
    system = get_system(_read(characters.system_of, slug=found["campaign"]))
    return Play(slug=found["campaign"], session=found["id"], pc=found["pc"],
                name=found["name"], system=system)


def briefing(play: Play) -> str:
    """What the GM is told each call: the sheet as it stands, the battle and its board (each
    combatant's range and role, and a line of guidance for each role on it), each foe's hit
    points, attacks and specials, and what waits."""
    sheet = _read(characters.one, slug=play.slug, pc=play.pc)["vitals"]
    lines = [f"SOLO PLAY. You are the GM; the player plays {play.name} (id {play.pc}).",
             f"{play.name}'s sheet now:"]
    lines += [f"- {f.label} ({f.name}): {json.dumps(sheet[f.name])}"
              for f in play.system.SHEET_FIELDS]
    battle = _read(solo_log.battle, session_id=play.session)
    if battle is not None:
        lines.append(f"Battle: round {battle['round']}, escalation die: {battle['escalation']}.")
        if isinstance(play.system, PositionSystem):
            board = _read(battle_board, session_id=play.session) or []
            lines += battle_describe(board, play.system, play.name)
        if isinstance(play.system, FoeSystem):
            roster = _read(foes.roster, session_id=play.session) or []
            lines += foe_tool.describe(roster, play.system)
    elif play.system.ESCALATION is not None:
        lines.append("No battle is on.")
    if play.recovery:
        lines.append("Interrupted turns. Use these existing rolls. Do not reroll or repeat "
                     "changes already reflected in the sheet or battle:")
        lines.extend(play.recovery)
    for wait in _read(solo_changes.pending, session_id=play.session):
        moves = ", ".join(f"{n} {d['from']} -> {d['to']}" for n, d in wait["fields"].items())
        lines.append(f"Waiting for the player's OK: {wait['id']}: {moves} ({wait['reason']}).")
    return "\n".join(lines)


def interrupted_actions(log: list[dict]) -> list[str]:
    """Replay committed GM work since the last answer. A tray command never saw it."""
    lines: list[str] = []
    interrupted = False
    for event in log:
        kind = event["kind"]
        if kind == "turn":
            interrupted = not event.get("reply")
            if not interrupted and not event.get("local_command"):
                lines.clear()
        elif interrupted:
            if kind == "roll" and event.get("who") == "gm":
                lines.append(f"- {event['id']} {event['expression']} = {event['total']} "
                             f"(dice {json.dumps(event['dice'])}, "
                             f"reason {json.dumps(event['reason'])})")
            elif kind == "foe_attack":
                keys = ("id", "foe", "attack", "natural", "total", "hit", "damage")
                lines.append("Foe attack: " + json.dumps({k: event.get(k) for k in keys}))
            elif kind == "sheet_change":
                lines.append(f"Sheet {event['status']} from {event['source']}: "
                             f"{json.dumps(event['fields'])}")
            elif kind == "foe" and event.get("action") == "hurt":
                lines.append(f"{event['roll']} already dealt {event['amount']} to "
                             f"{json.dumps(event['who'])}")
    return lines


def _agent(found: dict) -> tuple[DMAgent, Play]:
    if found["id"] in _AGENTS:
        return _AGENTS[found["id"]]
    play = _play(found)
    agent = DMAgent(
        campaign_id=play.slug, canon=CampaignRetriever(campaign=play.slug),
        system=play.system.KEY, tools=tools_for(play),
        briefing=partial(briefing, play), memory_turns=MEMORY_TURNS,
    )
    log = _read(solo_log.events, session_id=play.session)
    play.rolls = {e["id"] for e in log if e["kind"] == "roll"}
    play.recovery = interrupted_actions(log)
    said = [e for e in log if e["kind"] == "turn" and e.get("reply")]
    for turn in said[-MEMORY_TURNS:]:
        agent.conversation.add_user_message(turn["player"])
        agent.conversation.add_assistant_message(turn["reply"])
    _AGENTS[found["id"]] = (agent, play)
    return agent, play


def state(play: Play) -> dict:
    return {"battle": _read(solo_log.battle, session_id=play.session),
            "board": _read(battle_board, session_id=play.session),
            "pending": _read(solo_changes.pending, session_id=play.session)}


async def turn(slug: str, session_id: str, message: str) -> dict:
    """One player turn: the GM's reply, its checks, and every event the turn made."""
    found = held(slug, session_id)
    async with _LOCKS.setdefault(session_id, asyncio.Lock()):
        agent, play = _agent(found)
        started = _write(solo_log.append, session_id=session_id, kind="turn",
                         data={"player": message, "reply": None, "checks": []})
        play.turn = started["id"]
        try:
            response = await agent.process_message(message, use_canon=False)
        except Exception:
            # Rebuild from committed events, dropping the unanswered conversation entry.
            _AGENTS.pop(session_id, None)
            _write(solo_log.finish_turn, event_id=started["id"], reply="",
                   checks=[{"check": "error", "detail": "the GM could not answer"}])
            raise
        if response.usage is None:
            # A typed command (`roll 2d6`) never reached the model: the player rolled.
            for result in response.tool_results:
                if result.get("type") == "dice":
                    record_roll(play, result["result"], reason=message, who="tray")
        finished = _write(solo_log.finish_turn, event_id=started["id"],
                          reply=response.message, checks=response.checks,
                          quotes=response.quotes, rulings=response.rulings,
                          local_command=response.usage is None)
        if response.usage is not None:
            play.recovery.clear()
    events = _read(solo_log.events, session_id=session_id, after=started["seq"])
    return {"turn": finished, "events": [finished, *events], "reply": response.message,
            "checks": response.checks, "usage": response.usage, "cost": response.cost,
            "model": agent.model, **state(play)}


def tray_roll(slug: str, session_id: str, expression: str, reason: str) -> dict:
    """A roll from the dice tray: the server's roller, logged as the player's."""
    found = held(slug, session_id)
    play = _AGENTS[session_id][1] if session_id in _AGENTS else _play(found)
    return log_roll(play, expression, reason=reason, who="tray")
