"""`make_ruling`: the DM marks a call it made with no book behind it.

A difficulty it set, a consequence it chose, a rule the books leave out. The tool only
records the call; the reply's `rulings` are read from these calls (`rulings_made`),
never from the prose, so the screen can mark exactly these as invented (DESIGN.md §6).
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from backend.model.text import Tool, ToolCall

NAME = "make_ruling"

#: A ruling is one call, said in a sentence or two.
MAX_LEN = 400


def ruling_tool() -> Tool:
    def handler(arguments: dict) -> str:
        ruling = str(arguments.get("ruling") or "").strip()
        if not ruling:
            return json.dumps({"error": "a ruling needs its words: what you decided"})
        reason = str(arguments.get("reason") or "").strip()
        return json.dumps({"ruling": ruling[:MAX_LEN], "reason": reason[:MAX_LEN]})

    return Tool(
        name=NAME,
        description=(
            "Record a ruling you make with no book behind it: a difficulty you set, a "
            "consequence you choose, or a rule the books don't cover. Call it every time, "
            "then say the ruling in your reply as your own call, never as the book's."
        ),
        schema={
            "type": "object",
            "properties": {
                "ruling": {"type": "string", "description": "The ruling, in a sentence."},
                "reason": {"type": "string", "description": "Why, in a line."},
            },
            "required": ["ruling"],
        },
        handler=handler,
    )


def rulings_made(calls: Sequence[ToolCall]) -> list[dict]:
    """Every recorded ruling of a turn, as `{ruling, reason}`."""
    made = []
    for call in calls:
        if call.name != NAME:
            continue
        try:
            out = json.loads(call.result)
        except (TypeError, ValueError):
            continue
        if isinstance(out, dict) and out.get("ruling"):
            made.append({"ruling": out["ruling"], "reason": out.get("reason", "")})
    return made
