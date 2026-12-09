"""Dungeons & Dragons 5e: its rule documents, their editions, and the default edition.

A campaign names its system; this module is where every 5e-specific fact lives.
"""

from __future__ import annotations

from backend.canon.srd import SRD51, DocSpec, Spec
from backend.system import Escalation, FieldKind, RuleDocument, SheetField, sheet

KEY = "dnd5e"
NAME = "Dungeons & Dragons 5th Edition"

#: Stored on books and sections as the year of the rules, a plain string.
EDITION_2014 = "2014"
EDITION_2024 = "2024"
DEFAULT_EDITION = EDITION_2024

#: How an answer names an edition. "5.5e" is never used; change the wording here.
EDITION_LABELS = {EDITION_2014: "2014 rules", EDITION_2024: "2024 rules"}


def edition_label(edition: str) -> str:
    return EDITION_LABELS[edition]


DM_PROMPT = """GAME SYSTEM: Dungeons & Dragons 5th Edition.
- The rule books are the System Reference Documents: 5.2.1 (2024 rules) and 5.1
  (2014 rules). Prefer the 2024 rules unless the campaign's house rules say 2014,
  and name the edition when the two differ.
- Roll advantage as 2d20kh1 and disadvantage as 2d20kl1. Look up everything else
  (checks, saves, conditions, spells) with `lookup_rule`."""


#: Measured off the real PDF (364 pages): headings are `GillSans-SemiBold` at
#: 26 / 18 / 14 / 12; a stat block names itself in that face at 14.8; the page
#: number is that face at 11; the footer is `GillSans` at 11, body prose 9.5.
#: The face also sets table heads and labels, so only the page number is dropped.
SRD52 = DocSpec(
    ladder={26.0: 1, 18.0: 2, 14.0: 3, 12.0: 4},
    heading_font="GillSans-SemiBold",
    page_number_size=11.0,
    footer_fonts=("GillSans",),
    footer_size=11.0,
    statblock_font="GillSans-SemiBold",
    statblock_size=14.8,
    keep_other_heading_font=True,
    small_caps_marker="-SC",
    entries={
        "Spells": Spec("SPELL", under=("Spell Descriptions",), level=4),
        "Rules Glossary": Spec("RULE", under=("Rules Definitions",), level=4),
        "Feats": Spec("RULE", under=("Feat Descriptions",), level=4),
        "Magic Items": Spec("ITEM", under=("Magic Items A-Z",), level=4),
        "Monsters A-Z": Spec("MONSTER", statblock=True),
        "Animals": Spec("MONSTER", statblock=True),
    },
)

_DEATH_SAVES = "{} is death saves: 0 to 3"

#: Exactly the vitals the table tracked before systems had sheets, with the same limits.
SHEET_FIELDS: tuple[SheetField, ...] = (
    SheetField("hp_current", "current HP", FieldKind.WHOLE, "health", default=1,
               in_play=True),
    SheetField("hp_max", "max HP", FieldKind.WHOLE, "health", default=1, min=1,
               refusal="a character needs at least 1 hit point to exist"),
    SheetField("temp", "temp HP", FieldKind.WHOLE, "health", default=0, in_play=True),
    SheetField("hit_dice_left", "hit dice left", FieldKind.WHOLE, "health", default=0,
               in_play=True),
    SheetField("saves_ok", "death saves made", FieldKind.WHOLE, "dying", default=0,
               min=0, max=3, in_play=True, refusal=_DEATH_SAVES.format("saves_ok")),
    SheetField("saves_fail", "death saves failed", FieldKind.WHOLE, "dying", default=0,
               min=0, max=3, in_play=True, refusal=_DEATH_SAVES.format("saves_fail")),
    SheetField("conditions", "conditions", FieldKind.WORDS, "status", default=(),
               max_len=24, in_play=True, vocabulary="conditions"),
    SheetField("notes", "notes", FieldKind.TEXT, "notes", default=""),
)

CONDITIONS: tuple[str, ...] = (
    "blinded", "charmed", "deafened", "exhaustion", "frightened", "grappled",
    "incapacitated", "invisible", "paralyzed", "petrified", "poisoned", "prone",
    "restrained", "stunned", "unconscious",
)

RULE_DOCUMENTS: dict[str, RuleDocument] = {
    "srd51": RuleDocument(
        key="srd51",
        title="System Reference Document 5.1",
        prefix="srd",
        edition=EDITION_2014,
        licence="Open Gaming License v1.0a",
        attribution=(
            "System Reference Document 5.1 Copyright 2023, Wizards of the Coast, LLC. "
            "Authors Mike Mearls, Jeremy Crawford, Chris Perkins, Rodney Thompson, "
            "Peter Lee, James Wyatt, Robert J. Schwalb, Bruce R. Cordell, "
            "Chris Sims, and Steve Townshend, based on original material by "
            "E. Gary Gygax and Dave Arneson."
        ),
        spec=SRD51,
        filename="SRD-OGL_V5.1.pdf",
    ),
    "srd52": RuleDocument(
        key="srd52",
        title="System Reference Document 5.2.1",
        prefix="srd52",
        edition=EDITION_2024,
        licence="CC-BY-4.0",
        attribution=(
            "This work includes material from the System Reference Document 5.2.1 "
            "(\"SRD 5.2.1\") by Wizards of the Coast LLC, available at "
            "https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the "
            "Creative Commons Attribution 4.0 International License, available at "
            "https://creativecommons.org/licenses/by/4.0/legalcode."
        ),
        spec=SRD52,
        filename="SRD_CC_v5.2.1.pdf",
        url="https://media.dndbeyond.com/compendium-images/srd/5.2/SRD_CC_v5.2.1.pdf",
        sha256="8974902d109d6e63672d7c490bde9ccf052410503d9cfa768237154fbc5e3d87",
    ),
}


#: 5e has no escalation die.
ESCALATION: Escalation | None = None

_DEATH_SAVES_FAILED = 3
_DEATH_WORDS = ("dying", "dead")


def needs_ok(field: str, before: object, after: object) -> str:
    """Why a GM change waits for the player's OK: a drop to 0 HP, or a death."""
    if field == "hp_current" and sheet.drops_to(before, after, 0):
        return f"drops the character to {after} HP"
    if field == "saves_fail" and sheet.reaches(before, after, _DEATH_SAVES_FAILED):
        return "fails the third death save"
    if field == "conditions" and (word := sheet.gains(before, after, _DEATH_WORDS)):
        return f"marks the character {word}"
    return ""


def status_labels(vitals: object) -> list[str]:
    """5e derives no status from the sheet."""
    return []
