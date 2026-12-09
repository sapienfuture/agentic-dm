"""Monsters typed in by hand: the ones the bestiary reader could not read.

They live in a local file the reader never writes, in the same shape as the cache's
`monsters`. Each is checked here, by name, and merged over what the reader found, so a
re-run of the reader keeps them. Nothing here holds book text; the template is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.system.dice import roll
from backend.system.thirteenth_age_monsters import Attack, Monster

_INT_FIELDS = ("level", "initiative", "ac", "pd", "md", "hp")


def template() -> dict[str, Any]:
    """A blank monster to copy from: invented values, one attack, one trigger."""
    foe = Monster.from_dict(
        {
            "name": "Example Foe",
            "level": 1,
            "role": "troop",
            "strength": "normal",
            "initiative": 3,
            "ac": 17,
            "pd": 15,
            "md": 11,
            "hp": 30,
            "tags": ["Humanoid"],
            "attacks": [
                {
                    "name": "Example strike",
                    "bonus": 6,
                    "defense": "AC",
                    "hit_damage": "8",
                    "miss_damage": "4",
                    "triggers": [
                        {"kind": "natural_at_least", "n": 16, "text": "An invented rider."}
                    ],
                }
            ],
            "specials": ["An invented special."],
        }
    )
    return {"monsters": [foe.to_dict()]}


def load_by_hand(path: Path) -> list[Monster]:
    """The hand-typed monsters in `path`; no file means none. Every bad entry is named at once."""
    if not path.is_file():
        return []
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))["monsters"]
    except (ValueError, KeyError, TypeError) as err:
        raise ValueError(
            f'{path.name}: not a file of the form {{"monsters": [...]}} ({err})'
        ) from err
    monsters: list[Monster] = []
    problems: list[str] = []
    for number, entry in enumerate(entries, start=1):
        label = entry.get("name") if isinstance(entry, dict) and entry.get("name") else None
        try:
            monsters.append(_check(entry))
        except (TypeError, ValueError, KeyError) as err:
            problems.append(f"{label or f'entry {number}'}: {err}")
    if problems:
        raise ValueError(
            f"{path.name} has {len(problems)} bad entries:\n  " + "\n  ".join(problems)
        )
    return monsters


def merge(read: list[Monster], by_hand: list[Monster]) -> list[Monster]:
    """The read monsters, a hand entry of the same name replacing it; new names go last."""
    typed = {m.name: m for m in by_hand}
    merged = [typed.pop(m.name, m) for m in read]
    return merged + [m for m in by_hand if m.name in typed]


def _check(entry: Any) -> Monster:
    if not isinstance(entry, dict):
        raise TypeError("an entry must be an object")
    if not isinstance(entry.get("name"), str) or not entry["name"].strip():
        raise ValueError("it needs a name")
    for key in _INT_FIELDS:
        if type(entry.get(key)) is not int:
            raise ValueError(f"{key} must be a whole number")
    for attack in entry.get("attacks", ()):
        _check_attack(attack)
    return Monster.from_dict(entry)


def _check_attack(data: Any) -> None:
    attack = Monster.from_dict({**template()["monsters"][0], "attacks": [data]}).attacks[0]
    if not isinstance(attack, Attack) or type(attack.bonus) is not int:
        raise ValueError(f"attack {data.get('name')!r}: bonus must be a whole number")
    for damage in (attack.hit_damage, attack.miss_damage):
        if damage:
            roll(damage)
