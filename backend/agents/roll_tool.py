"""`roll`: every die the DM rolls goes through the one roller (`backend.system.dice`).

The DM never writes a roll itself; the post-turn check (`checks.py`) compares any
roll in the reply with the calls made here. A modifier argument leaves room for
battle state the DM adds (the escalation die, milestone 3) without building it.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence

from backend.model.text import Tool, ToolCall
from backend.system.dice import Roll, roll

NAME = "roll"

_DROP_LOWEST = re.compile(r"(\d+)\s*d\s*(\d+)\s+drop\s+lowest", re.IGNORECASE)


def keep_notation(expression: str) -> str:
    """The old "4d6 drop lowest" wording, as the roller's `4d6kh3`."""
    return _DROP_LOWEST.sub(lambda m: f"{m[1]}d{m[2]}kh{max(int(m[1]) - 1, 1)}", expression)


def payload(dice: Roll) -> dict:
    """A roll as a client or the model reads it; `kept` (and `rolls`) are the kept faces."""
    kept = [d.value for d in dice.dice if d.kept]
    return {
        "expression": dice.expression,
        "rolls": kept,
        "kept": kept,
        "dice": [{"sides": d.sides, "value": d.value, "kept": d.kept} for d in dice.dice],
        "modifier": dice.modifier,
        "total": dice.total,
        "critical": dice.critical,
    }


def roll_tool(rng: random.Random | None = None) -> Tool:
    def handler(arguments: dict) -> str:
        expression = keep_notation(str(arguments.get("expression") or "").strip())
        modifier = arguments.get("modifier")
        if modifier:
            expression = f"{expression}{int(modifier):+d}"
        try:
            rolled = roll(expression, rng=rng)
        except ValueError as bad:
            return json.dumps({"error": str(bad)})
        out = payload(rolled)
        if arguments.get("reason"):
            out["reason"] = str(arguments["reason"])
        return json.dumps(out)

    return Tool(
        name=NAME,
        description=(
            "Roll dice. Use for EVERY roll the game needs (attacks, damage, checks, "
            "saves, monsters, random results); never write a roll yourself. Notation: "
            "NdM, +/-K, kh/kl (keep highest/lowest), several terms (1d20+5, 2d6+1d4, "
            "2d20kh1). Report the returned expression and total as `[1d20+5 = 17]`."
        ),
        schema={
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "Dice notation."},
                "modifier": {
                    "type": "integer",
                    "description": "An extra bonus or penalty to add to the total.",
                },
                "reason": {"type": "string", "description": "What the roll is for."},
            },
            "required": ["expression"],
        },
        handler=handler,
    )


#: The key under which another tool reports the dice code rolled for it, each
#: `{expression, total, kept}`, so a reply may quote them like a roll.
ROLLED = "dice_rolled"


def rolls_made(calls: Sequence[ToolCall]) -> list[dict]:
    """Every successful `roll` result of a turn, as payloads, and the dice any other tool
    says code rolled for it (`ROLLED`)."""
    made = []
    for call in calls:
        try:
            out = json.loads(call.result)
        except (TypeError, ValueError):
            continue
        if not isinstance(out, dict):
            continue
        if call.name == NAME and "total" in out:
            made.append(out)
        elif call.name != NAME:
            made += [r for r in out.get(ROLLED) or () if isinstance(r, dict) and "total" in r]
    return made
