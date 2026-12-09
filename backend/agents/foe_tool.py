"""The GM's foe tools in a solo session: `add_foe`, `foe_attack` and `hurt_foe`.

Each call writes through `backend/campaign/foes.py`, which checks it against the campaign's
system and logs it. Code rolls every foe attack, reads the hero's defense from the sheet,
fires the triggers the natural roll earns and writes the sheet; the GM chooses only which
foe acts, which attack, and the target. A refusal goes back as `{"error": ...}` and writes
nothing. Stat blocks come from the system's local bestiary; no game term is named here.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime

from backend.agents.roll_tool import ROLLED
from backend.campaign import foes
from backend.campaign.foe_reconcile import foe_rolls
from backend.core.database import neo4j_session
from backend.model.text import Tool
from backend.system import FoeSystem, PositionSystem


def _write(fn: Callable, **kw) -> dict:
    at = datetime.now(UTC).isoformat()
    with neo4j_session() as session:
        return session.execute_write(lambda tx: fn(tx, at=at, **kw))


def _refusal(exc: Exception) -> str:
    return json.dumps({"error": str(exc)})


def _shown(event: dict) -> dict:
    return {k: v for k, v in event.items() if k not in ("at", "block")}


def _add_foe(play, system: FoeSystem) -> Tool:
    words = system.POSITIONING if isinstance(system, PositionSystem) else None
    apart = list(words.apart) if words else []

    def handler(arguments: dict) -> str:
        args = dict(arguments)
        try:
            block = system.find_foe(str(args.pop("monster", "") or ""))
            event = _write(foes.add, session_id=play.session, block=block, args=args)
        except (ValueError, LookupError) as bad:
            return _refusal(bad)
        return json.dumps(_shown(event))

    return Tool(
        name="add_foe",
        description=(
            "Bring a foe from the bestiary into the battle that is on: its stat block is "
            "copied in with its hit points, and it joins the board as a combatant (so don't "
            "also `position` `add` it). `monster` is the bestiary name; `who` names this one "
            "(default the monster's name, numbered if taken). A group of weak foes that share "
            "one pool of hit points is one entry with `count`. `extras: true` turns on the "
            "stat block's optional extra powers; leave it off unless you mean it."
        ),
        schema={
            "type": "object",
            "properties": {
                "monster": {"type": "string", "description": "The stat block's name."},
                "who": {"type": "string"},
                "range": {"type": "string", **({"enum": apart} if apart else {})},
                "role": {"type": "string", **({"enum": list(system.ROLES)}
                                              if isinstance(system, PositionSystem) else {})},
                "count": {"type": "integer", "minimum": 1},
                "extras": {"type": "boolean"},
                "flees": {"type": "boolean"},
            },
            "required": ["monster", "range"],
        },
        handler=handler,
    )


def _foe_attack(play, system: FoeSystem) -> Tool:
    def handler(arguments: dict) -> str:
        try:
            out = _write(foes.attack, session_id=play.session, args=dict(arguments),
                         rng=play.rng)
        except (ValueError, LookupError) as bad:
            return _refusal(bad)
        change = out["sheet_change"]
        shown = _shown(out["event"])
        shown[ROLLED] = [{"expression": r["expression"], "total": r["total"],
                          "kept": [d["value"] for d in r["dice"]]}
                         for r in foe_rolls(out["event"])]
        if change is None:
            shown["sheet_change"] = None
        elif change["status"] == "proposed":
            shown["sheet_change"] = {"proposed": change["id"], "fields": change["fields"],
                                     "waits_for_ok": change["needs_ok"],
                                     "note": "Not written yet: tell the player it waits for "
                                             "their OK."}
        else:
            shown["sheet_change"] = {"applied": change["id"], "fields": change["fields"]}
        return json.dumps(shown)

    return Tool(
        name="foe_attack",
        description=(
            f"Make one foe's attack on {play.name}. You choose the foe, the attack (by its "
            "name in the stat block) and the target; code rolls it against the hero's "
            "defense, fires each triggered power the natural roll earns, and writes the "
            "damage and conditions to the sheet. Narrate only what it returns: `rider` is the "
            "stat block's own words for an effect code can't apply. A limited-use power is "
            "refused once spent. Never roll a foe's attack with `roll`."
        ),
        schema={
            "type": "object",
            "properties": {
                "foe": {"type": "string", "description": "The foe's name in the battle."},
                "attack": {"type": "string"},
                "target": {"type": "string", "description": f"{play.name}."},
            },
            "required": ["foe", "attack", "target"],
        },
        handler=handler,
    )


def _hurt_foe(play, system: FoeSystem) -> Tool:
    def handler(arguments: dict) -> str:
        try:
            event = _write(foes.hurt, session_id=play.session, args=dict(arguments))
        except (ValueError, LookupError) as bad:
            return _refusal(bad)
        return json.dumps(_shown(event))

    return Tool(
        name="hurt_foe",
        description=(
            "Take damage off a foe: `roll` is the id of the logged damage roll, and its "
            "total is the damage (`scale` double for a crit, half for half damage). Roll "
            "damage for each foe. A group's damage spills from one member to the next. "
            "The board marks a foe hurt badly enough and removes one that is down; the "
            "result says how many of a group fell. Never just say a foe lost hit points."
        ),
        schema={
            "type": "object",
            "properties": {
                "foe": {"type": "string"},
                "roll": {"type": "string", "description": "The damage roll's id."},
                "scale": {"type": "string", "enum": ["double", "half"]},
                "amount": {"type": "integer", "minimum": 0,
                           "description": "Optional: the damage you expect, as a check."},
                "why": {"type": "string"},
            },
            "required": ["foe", "roll"],
        },
        handler=handler,
    )


def foe_tools(play, system: FoeSystem) -> list[Tool]:
    """The foe tools for one solo session (`play` is its `sheet_tool.Play`)."""
    return [_add_foe(play, system), _foe_attack(play, system), _hurt_foe(play, system)]


def describe(roster: list[dict], system: FoeSystem) -> list[str]:
    """The foes for the GM's briefing, in the system's words."""
    if not roster:
        return []
    lines = ["Foes (from their stat blocks; use `foe_attack` for their attacks):"]
    for foe in roster:
        lines += system.describe_foe(foe["name"], foe["block"], foe["state"], foe["used"])
    return lines


__all__ = ["describe", "foe_tools"]
