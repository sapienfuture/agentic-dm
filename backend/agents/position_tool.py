"""The GM's `position` tool: the battle board in a solo session, changed only through here.

Each call writes one `position` event through `backend/campaign/battle.py`, which checks it
against the campaign's system. A refusal goes back to the model as `{"error": ...}` and
writes nothing. Range words, roles and intents come from the system's declaration, so none
are named here.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from backend.campaign import battle
from backend.core.database import neo4j_session
from backend.model.text import Tool
from backend.system import PositionSystem


def _place(session_id: str, arguments: dict) -> dict:
    at = datetime.now(UTC).isoformat()
    with neo4j_session() as session:
        return session.execute_write(
            lambda tx: battle.place(tx, session_id=session_id, args=arguments, at=at))


def position_tool(session: str, hero: str, system: PositionSystem) -> Tool:
    """The tool for one solo session; `hero` is the character's name."""
    words = system.POSITIONING

    def handler(arguments: dict) -> str:
        try:
            event = _place(session, dict(arguments))
        except (ValueError, LookupError) as bad:
            return json.dumps({"error": str(bad)})
        return json.dumps({k: v for k, v in event.items() if k != "at"})

    ranges = ", ".join(words.ranges)
    return Tool(
        name="position",
        description=(
            f"Move combatants on the battle board. Ranges are from {hero}, nearest "
            f"first: {ranges}. The board is the only record of where anyone stands, so every "
            "move goes here before you narrate it. Actions: `add` a combatant as it joins "
            f"(`range` {' or '.join(words.apart)}, a `role`, `flees: true` for one that runs "
            f"once {words.bloodied}); `engage` `who` with `target` (an intercept is an engage "
            f"made out of turn); `disengage` `who` from everyone, naming the {words.leave_check} "
            "roll you made with `roll` as `roll` and `success: false` when it fails; `move` "
            f"`who` to another range; `hold` a foe where it is; `mark` one {words.bloodied}; "
            "`remove` one that is defeated or flees. On each foe's turn log its `intent` with "
            "its move, before you narrate it."
        ),
        schema={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": list(battle.ACTIONS)},
                "who": {"type": "string", "description": f"A combatant's name, or {hero}."},
                "target": {"type": "string", "description": "Who `who` engages."},
                "range": {"type": "string", "enum": list(words.ranges)},
                "role": {"type": "string", "enum": list(system.ROLES)},
                "side": {"type": "string", "enum": list(battle.SIDES)},
                "intent": {"type": "string", "enum": list(system.INTENTS)},
                "flees": {"type": "boolean"},
                "roll": {"type": "string", "description": f"The {words.leave_check} roll's id."},
                "success": {"type": "boolean"},
            },
            "required": ["action", "who"],
        },
        handler=handler,
    )
