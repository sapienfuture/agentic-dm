"""The GM's play tools for a solo session: a logged `roll`, `change_sheet`, `escalation`,
`position` (in `position_tool`) and the foe tools (in `foe_tool`).

Each writes through the campaign layer (`solo_log`, `solo_changes`), so the sheet is the
only record of a character's state and every roll and change is an event in the log.
A refusal goes back to the model as `{"error": ...}` and writes nothing. Field names and
die rules come from the campaign's system; none are named here.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from backend.agents import roll_tool
from backend.agents.foe_tool import foe_tools
from backend.agents.position_tool import position_tool
from backend.campaign import solo_changes, solo_log
from backend.core.database import neo4j_session
from backend.model.text import Tool
from backend.system import FoeSystem, GameSystem, PositionSystem
from backend.system.dice import roll


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class Play:
    """One solo session as the tools see it; `turn` is the turn event being answered."""

    slug: str
    session: str
    pc: str
    name: str
    system: GameSystem
    turn: str = ""
    rng: random.Random | None = None
    #: Roll event ids made this session, so a change may name one as its reason.
    rolls: set[str] = field(default_factory=set)
    recovery: list[str] = field(default_factory=list)


def _write(fn: Callable, **kw) -> dict:
    with neo4j_session() as session:
        return session.execute_write(lambda tx: fn(tx, at=now_iso(), **kw))


def log_roll(play: Play, expression: str, *, reason: str, who: str,
             modifier: int | None = None) -> dict:
    """Roll with the one roller and log it; a bad expression raises and logs nothing."""
    expression = roll_tool.keep_notation(expression.strip())
    if modifier:
        expression = f"{expression}{int(modifier):+d}"
    return record_roll(play, roll_tool.payload(roll(expression, rng=play.rng)),
                       reason=reason, who=who)


def record_roll(play: Play, rolled: dict, *, reason: str, who: str) -> dict:
    """Log a roll the one roller already made (`roll_tool.payload` shape)."""
    event = _write(solo_log.append, session_id=play.session, kind="roll", data={
        "expression": rolled["expression"], "dice": rolled["dice"],
        "modifier": rolled["modifier"], "total": rolled["total"],
        "critical": rolled["critical"], "reason": reason, "who": who})
    play.rolls.add(event["id"])
    return event


def _refusal(exc: Exception) -> str:
    return json.dumps({"error": str(exc)})


def _roll(play: Play) -> Tool:
    built = roll_tool.roll_tool(play.rng)

    def handler(arguments: dict) -> str:
        try:
            event = log_roll(play, str(arguments.get("expression") or ""),
                             reason=str(arguments.get("reason") or ""), who="gm",
                             modifier=arguments.get("modifier"))
        except ValueError as bad:
            return _refusal(bad)
        rolled = {k: event[k] for k in ("expression", "dice", "modifier", "total",
                                        "critical", "reason")}
        kept = [d["value"] for d in event["dice"] if d["kept"]]
        return json.dumps({**rolled, "rolls": kept, "kept": kept, "id": event["id"]})

    return Tool(name=built.name, schema=built.schema, handler=handler,
                description=built.description + " Each roll is logged; its `id` may be "
                "given as `roll` to `change_sheet`.")


def _is_this_pc(play: Play, asked: str) -> bool:
    return asked.strip().lower() in {play.pc.lower(), play.name.lower()}


def _change_sheet(play: Play) -> Tool:
    def handler(arguments: dict) -> str:
        asked = str(arguments.get("pc") or "")
        if not _is_this_pc(play, asked):
            return _refusal(ValueError(f"only {play.name} ({play.pc}) plays in this session"))
        named = str(arguments.get("roll") or "")
        if named and named not in play.rolls:
            return _refusal(ValueError(f"no roll {named!r} in this session"))
        try:
            event = _write(solo_changes.change, session_id=play.session,
                           changes=list(arguments.get("changes") or []),
                           reason=str(arguments.get("why") or ""),
                           source=named or play.turn)
        except (ValueError, LookupError, TypeError, AttributeError) as bad:
            return _refusal(bad)
        if event["status"] == "proposed":
            return json.dumps({"proposed": event["id"], "fields": event["fields"],
                               "waits_for_ok": event["needs_ok"],
                               "note": "Not written yet: tell the player it waits for "
                                       "their OK."})
        return json.dumps({"applied": event["id"], "fields": event["fields"]})

    in_play = [f.name for f in play.system.SHEET_FIELDS if f.in_play]
    return Tool(
        name="change_sheet",
        description=(
            "Change the character's sheet during play: damage, healing, recoveries, "
            "conditions, power uses. The sheet is the only record, so every change goes "
            "here; never just say a number changed. Fields you may change: "
            f"{', '.join(in_play)}. Each change sets `value`, or a whole-number `delta`, "
            "or `add`/`remove` words for a list. A change that would drop the character "
            "to 0 HP or below, or kill them, waits for the player's OK."
        ),
        schema={
            "type": "object",
            "properties": {
                "pc": {"type": "string", "description": "The character's name or id."},
                "changes": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "field": {"type": "string", "enum": in_play},
                        "value": {},
                        "delta": {"type": "integer"},
                        "add": {"type": "array", "items": {"type": "string"}},
                        "remove": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["field"],
                }},
                "why": {"type": "string", "description": "What caused it, in a few words."},
                "roll": {"type": "string", "description": "The id of the roll behind it."},
            },
            "required": ["pc", "changes", "why"],
        },
        handler=handler,
    )


def _escalation(play: Play) -> Tool:
    die = play.system.ESCALATION

    def handler(arguments: dict) -> str:
        try:
            event = _write(solo_log.escalate, session_id=play.session,
                           action=str(arguments.get("action") or ""),
                           hold=bool(arguments.get("hold")))
        except (ValueError, LookupError) as bad:
            return _refusal(bad)
        return json.dumps({k: v for k, v in event.items() if k not in ("at",)})

    return Tool(
        name="escalation",
        description=(
            "Run a battle's escalation die. `start` when a battle begins (round 1, die "
            f"{die.start}); `advance` at the start of each new round (the die rises by "
            f"{die.step}, to at most {die.cap}; `hold: true` keeps it where it is when the "
            "heroes avoid the fight); `end` when the battle is over. Add the die to the "
            "hero's attack rolls yourself, as `roll`'s modifier."
        ),
        schema={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "advance", "end"]},
                "hold": {"type": "boolean"},
            },
            "required": ["action"],
        },
        handler=handler,
    )


def tools_for(play: Play) -> list[Tool]:
    """The play tools; `escalation` only where the system has the die, `position` only where
    it has a board, and the foe tools only where it has foe rules and a board."""
    tools = [_roll(play), _change_sheet(play)]
    if play.system.ESCALATION is not None:
        tools.append(_escalation(play))
    if isinstance(play.system, PositionSystem):
        tools.append(position_tool(play.session, play.name, play.system))
        if isinstance(play.system, FoeSystem):
            tools += foe_tools(play, play.system)
    return tools
