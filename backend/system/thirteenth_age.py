"""13th Age 2nd Edition: its rule documents and edition.

Both books are private drafts the owner supplies under data/, so nothing here names a
download or a checksum, and their text never enters git. The readers come later.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from typing import Any

from backend.system import RuleDocument
from backend.system.thirteenth_age_monsters import AttackResult, Monster, resolve_attack

KEY = "13th-age-2e"
NAME = "13th Age 2nd Edition"

#: The May 2025 playtest drafts.
EDITION = "2e-draft-2025-05"
EDITION_LABELS = {EDITION: "2nd Edition draft (May 2025)"}


def edition_label(edition: str) -> str:
    return EDITION_LABELS[edition]


DM_PROMPT = """GAME SYSTEM: 13th Age 2nd Edition (May 2025 draft).
- The rule books are the Heroes' Handbook and the Gamemaster's Guide.
- Play to the pillars: each hero's One Unique Thing, their backgrounds (used for
  skill checks instead of a skill list), and their relationships with the icons.
  Bring icon relationship results into the story, and offer complications.
- Look up the mechanics (checks, attacks against AC, PD or MD, recoveries) with
  `lookup_rule` like any other rule.
- The escalation die is not tracked yet: when the player tells you its value, pass
  it to `roll` as the modifier on the attacks it applies to."""


_LICENCE = "Owner's copy (private draft)"
_ATTRIBUTION = "13th Age 2nd Edition draft, Pelgrane Press and Fire Opal Media."

RULE_DOCUMENTS: dict[str, RuleDocument] = {
    "heroes-handbook": RuleDocument(
        key="heroes-handbook",
        title="13th Age 2e Heroes' Handbook",
        prefix="13a2e-hh",
        edition=EDITION,
        licence=_LICENCE,
        attribution=_ATTRIBUTION,
        spec=None,
        filename="13a2e-heroes-handbook.pdf",
    ),
    "gm-guide": RuleDocument(
        key="gm-guide",
        title="13th Age 2e Gamemaster's Guide",
        prefix="13a2e-gm",
        edition=EDITION,
        licence=_LICENCE,
        attribution=_ATTRIBUTION,
        spec=None,
        filename="13a2e-gamemasters-guide.pdf",
    ),
}


def resolve_foe_attack(
    foe: Mapping[str, Any], attack: str, target_defense: int, *, rng: random.Random | None = None
) -> AttackResult:
    """Resolve one named attack of a foe given as plain stat-block data."""
    block = foe if isinstance(foe, Monster) else Monster.from_dict(foe)
    return resolve_attack(block, block.attack(attack), target_defense, rng=rng)
