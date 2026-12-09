"""13th Age 2nd Edition: its rule documents and edition.

Both books are private drafts the owner supplies under data/, so nothing here names a
download or a checksum, and their text never enters git. `backend/canon/outline.py` reads them.
"""

from __future__ import annotations

import random
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from backend.canon.outline import ChapterSpan, OutlineSpec
from backend.system import (
    Escalation,
    FieldKind,
    Positioning,
    RuleDocument,
    SheetField,
    sheet,
)
from backend.system.thirteenth_age_monsters import AttackResult, Monster, resolve_attack

KEY = "13th-age-2e"
#: The hand-written rules eval, scored on Seth's machine (the books never reach CI).
EVAL_QUESTIONS = Path("evals/rules-questions-13th-age.yaml")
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
- Run battles with the `escalation` tool: start, advance at the start of each new
  round, end. Add the die's value to the hero's attack rolls yourself, as the
  `modifier` of `roll`; monsters don't add it unless their stat block says so."""


#: Measured off the real PDFs (PDF page = printed page + 14 in both). Headings are
#: `MasonSerifOT-Bold` 24 and 22, `WarnockPro-Bold` 14 (and 16 for a stat block name in
#: the Gamemaster's Guide) and `WarnockPro-BoldIt` 12 (a spell or power name); body prose
#: is `WarnockPro-Regular` 9. `WarnockPro-Bold` 12 is a sidebar title and stays prose.
#: The running header sits above y=60 and the folio is `SofiaSansCondensed-Light`.
_HEADINGS = (
    ("MasonSerifOT-Bold", 24.0), ("MasonSerifOT-Bold", 22.0),
    ("WarnockPro-Bold", 16.0), ("WarnockPro-Bold", 14.0),
    ("WarnockPro-BoldIt", 12.0),
)

HEROES_HANDBOOK = OutlineSpec(
    chapters=(
        ChapterSpan("Introduction", 15),
        ChapterSpan("Example of Play", 19),
        ChapterSpan("Creating Characters", 37),
        ChapterSpan("Kin", 43),
        ChapterSpan("Classes", 67),
        ChapterSpan("Unique Heroes", 215),
        ChapterSpan("Icons & Icon Connections", 237),
        ChapterSpan("Combat Rules", 305),
    ),
    end_page=330,
    headings=_HEADINGS,
    drop_fonts=("SofiaSansCondensed",),
)

GM_GUIDE = OutlineSpec(
    chapters=(
        ChapterSpan("Introduction", 15),
        ChapterSpan("The Dragon Empire", 17),
        ChapterSpan("Running the Game", 47),
        ChapterSpan("Monsters", 72, kind="MONSTER"),
        ChapterSpan("Treasure", 183),
    ),
    end_page=207,
    headings=_HEADINGS,
    drop_fonts=("SofiaSansCondensed",),
)

_LICENCE = "Owner's copy (private draft)"
_ATTRIBUTION = "13th Age 2nd Edition draft, Pelgrane Press and Fire Opal Media."

RULE_DOCUMENTS: dict[str, RuleDocument] = {
    "heroes-handbook": RuleDocument(
        key="heroes-handbook",
        title="13th Age 2e Heroes' Handbook",
        prefix="13a2hh",
        edition=EDITION,
        licence=_LICENCE,
        attribution=_ATTRIBUTION,
        spec=HEROES_HANDBOOK,
        filename="13a2e-heroes-handbook.pdf",
        public=False,
    ),
    "gm-guide": RuleDocument(
        key="gm-guide",
        title="13th Age 2e Gamemaster's Guide",
        prefix="13a2gmg",
        edition=EDITION,
        licence=_LICENCE,
        attribution=_ATTRIBUTION,
        spec=GM_GUIDE,
        filename="13a2e-gamemasters-guide.pdf",
        public=False,
    ),
}


_W, _T, _C, _R = FieldKind.WHOLE, FieldKind.TEXT, FieldKind.CHOICE, FieldKind.RECORDS


def _ability(name: str) -> SheetField:
    return SheetField(name, name, _W, "abilities", default=10, min=1, max=30)


#: The play-ready core sheet. Names are the game's own terms; the player types the rest.
SHEET_FIELDS: tuple[SheetField, ...] = (
    SheetField("level", "level", _W, "identity", default=1, min=1, max=10),
    SheetField("class", "class", _T, "identity", default="", max_len=40),
    SheetField("kin", "kin", _T, "identity", default="", max_len=40),
    *(_ability(n) for n in ("strength", "constitution", "dexterity",
                            "intelligence", "wisdom", "charisma")),
    # Hit points go below zero before a hero dies, so current HP has no floor.
    SheetField("hp_current", "current HP", _W, "health", default=1, in_play=True),
    SheetField("hp_max", "max HP", _W, "health", default=1, min=1,
               refusal="a character needs at least 1 hit point to exist"),
    SheetField("temp", "temp HP", _W, "health", default=0, min=0, in_play=True),
    SheetField("ac", "AC", _W, "defenses", default=10, min=0, max=60),
    SheetField("pd", "PD", _W, "defenses", default=10, min=0, max=60),
    SheetField("md", "MD", _W, "defenses", default=10, min=0, max=60),
    SheetField("initiative_bonus", "initiative", _W, "defenses", default=0,
               min=-10, max=30),
    SheetField("recoveries", "recoveries left", _W, "recoveries", default=8, min=0,
               max=30, in_play=True),
    SheetField("recoveries_max", "recoveries", _W, "recoveries", default=8, min=0, max=30),
    SheetField("recovery_die", "recovery dice", _T, "recoveries", default="1d8",
               max_len=20),
    SheetField("one_unique_thing", "One Unique Thing", _T, "story", default="",
               max_len=400),
    SheetField("backgrounds", "backgrounds", _R, "story", default=(), max_len=12, subfields=(
        SheetField("name", "background", _T, "story", default="", max_len=80),
        SheetField("points", "points", _W, "story", default=1, min=1, max=5),
    )),
    SheetField("icon_relationships", "icon relationships", _R, "story", default=(),
               max_len=12, subfields=(
        SheetField("icon", "icon", _T, "story", default="", max_len=60),
        SheetField("attitude", "relationship", _C, "story", default="positive",
                   choices=("positive", "conflicted", "negative")),
        SheetField("points", "points", _W, "story", default=1, min=1, max=3),
    )),
    SheetField("powers", "powers", _R, "powers", default=(), max_len=60, in_play=True,
               subfields=(
        SheetField("name", "power", _T, "powers", default="", max_len=80),
        SheetField("usage", "usage", _C, "powers", default="at-will",
                   choices=("at-will", "per battle", "per arc", "daily")),
        SheetField("used", "used", _W, "powers", default=0, min=0, max=9),
        SheetField("notes", "notes", _T, "powers", default="", max_len=400),
    )),
    # 2e tracks dying with Skulls; most heroes die at five, one feat at six.
    SheetField("skulls", "Skulls (death saves)", _W, "dying", default=0, min=0, max=6,
               in_play=True),
    SheetField("conditions", "conditions", FieldKind.WORDS, "status", default=(),
               max_len=24, in_play=True, vocabulary="conditions"),
    SheetField("notes", "notes", _T, "notes", default=""),
)

#: An invented, filled sheet for screenshots and flow walks (`backend.scripts.seed_screens`):
#: every group the panel draws has something in it, and current HP sits below max.
SAMPLE_SHEET: dict[str, object] = {
    "level": 3, "class": "rogue", "kin": "half-elf",
    "strength": 10, "constitution": 12, "dexterity": 18,
    "intelligence": 14, "wisdom": 11, "charisma": 16,
    "hp_max": 42, "hp_current": 19, "temp": 4,
    "ac": 18, "pd": 16, "md": 13, "initiative_bonus": 7,
    "recoveries": 6, "recoveries_max": 8, "recovery_die": "3d8",
    "one_unique_thing": "I was born during an eclipse and my shadow is a half-step late.",
    "backgrounds": [{"name": "Dockside fence", "points": 4},
                    {"name": "Lamplighter's apprentice", "points": 2},
                    {"name": "Failed temple novice", "points": 2}],
    "icon_relationships": [{"icon": "the Lantern Queen", "attitude": "positive", "points": 2},
                           {"icon": "the Iron Abbot", "attitude": "conflicted", "points": 1}],
    "powers": [
        {"name": "Quick stab", "usage": "at-will", "used": 0,
         "notes": "Melee, Dex vs AC. Hit: 1d8 + Dex."},
        {"name": "Slip the net", "usage": "per battle", "used": 1,
         "notes": "Disengage as a free action once per battle."},
        {"name": "Twin-moon gambit", "usage": "per arc", "used": 0,
         "notes": "Reroll one missed attack."},
        {"name": "Long night's luck", "usage": "daily", "used": 0,
         "notes": "Turn one hit against you into a miss."},
    ],
    "skulls": 0, "conditions": ["dazed"],
    "notes": "Owes the harbourmaster a favour. Has the Lantern Queen's token.",
}

CONDITIONS: tuple[str, ...] = (
    "confused", "dazed", "fear", "helpless", "hindered", "shocked", "stuck",
    "stunned", "vulnerable", "weakened",
)


def resolve_foe_attack(
    foe: Mapping[str, Any], attack: str, target_defense: int, *, rng: random.Random | None = None
) -> AttackResult:
    """Resolve one named attack of a foe given as plain stat-block data."""
    block = foe if isinstance(foe, Monster) else Monster.from_dict(foe)
    return resolve_attack(block, block.attack(attack), target_defense, rng=rng)


#: Heroes' Handbook, combat chapter: 0 in round one, +1 a round from round two, at most 6.
ESCALATION = Escalation(start=0, step=1, cap=6)

#: Heroes' Handbook, combat chapter: three ranges, and leaving engagement takes a disengage
#: check. A foe at half its hit points or less is staggered. Game terms only, no book text.
POSITIONING = Positioning(ranges=("engaged", "nearby", "far away"), leave_check="disengage",
                          bloodied="staggered")

#: Gamemaster's Guide, monster roles; each line is our own guidance for playing the role.
ROLES: dict[str, str] = {
    "archer": "Stays far away and shoots; never engages by choice, and backs off when a hero "
              "closes in.",
    "blocker": "Guards the weaker foes behind it: intercepts a hero who goes for them.",
    "caster": "Keeps its distance and casts; disengages when a hero engages it.",
    "leader": "Hangs back near its allies, sends them at the hero and lets them take the hits.",
    "spoiler": "Hinders rather than kills: goes for the hero's weak defense and conditions, then "
               "slips away.",
    "troop": "The front line: engages the nearest hero and holds them in place.",
    "wrecker": "Charges the most dangerous hero and hits as hard as it can.",
    "mook": "Weak and many: swarms the hero in a pack and falls in groups.",
}

#: What a foe means to do on its turn, and the board actions each may go with. An
#: intercept is an engage made out of turn.
INTENTS: dict[str, tuple[str, ...]] = {
    "engage": ("engage", "move", "hold"),
    "hold back": ("hold", "move", "disengage"),
    "intercept": ("engage",),
    "retreat": ("move", "disengage", "remove"),
}

#: Most heroes die at five Skulls (a feat makes it six; five still waits for an OK).
_DEATH_SKULLS = 5
_DEATH_WORDS = ("dying", "dead")


def needs_ok(field: str, before: object, after: object) -> str:
    """Why a GM change waits for the player's OK: a drop to 0 HP or below, or a death."""
    if field == "hp_current" and sheet.drops_to(before, after, 0):
        return f"takes the hero to {after} HP (0 or below)"
    if field == "skulls" and sheet.reaches(before, after, _DEATH_SKULLS):
        return f"gives the hero a killing Skull ({after})"
    if field == "conditions" and (word := sheet.gains(before, after, _DEATH_WORDS)):
        return f"marks the hero {word}"
    return ""


def status_labels(vitals: Mapping[str, Any]) -> list[str]:
    """Staggered: above 0 HP and at or below half of max (Heroes' Handbook, Combat)."""
    current, maximum = vitals.get("hp_current"), vitals.get("hp_max")
    if not isinstance(current, int) or not isinstance(maximum, int) or maximum < 1:
        return []
    return ["staggered"] if 0 < current and 2 * current <= maximum else []
