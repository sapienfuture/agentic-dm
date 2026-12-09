"""Game systems. A campaign names one by key; everything specific to a system lives in
its own module here, so no other package hard-codes a rule set.

Each module offers `KEY`, `NAME`, `RULE_DOCUMENTS`, `DM_PROMPT`, `edition_label(edition)`,
its character sheet as `SHEET_FIELDS` and `CONDITIONS`, and its play rules as
`ESCALATION` and `needs_ok(field, before, after)`. A system with a position board also
offers `POSITIONING`, `ROLES` and `INTENTS` (`PositionSystem`). They are loaded by name on
first use, so this package never imports the modules that import it.
"""

from __future__ import annotations

import importlib
import random
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol, cast, runtime_checkable

from backend.canon.outline import OutlineSpec
from backend.canon.srd import DocSpec

#: The key a campaign has when it names none.
DEFAULT_SYSTEM = "dnd5e"

_MODULES = {
    "dnd5e": "backend.system.dnd5e",
    "13th-age-2e": "backend.system.thirteenth_age",
}


@dataclass(frozen=True)
class RuleDocument:
    """One rules PDF and how to read it."""

    key: str
    title: str
    #: Every id the loader writes starts `prefix:`; a reload clears only that.
    prefix: str
    edition: str
    licence: str
    attribution: str
    #: How to read the PDF. None until a reader for it exists.
    spec: DocSpec | OutlineSpec | None
    filename: str
    #: Where to download it, and the checksum it must have; None where not pinned
    #: (a private file the owner supplies under data/).
    url: str | None = None
    sha256: str | None = None
    #: False for a private book: its owner searches it, players never read it.
    public: bool = True


class FieldKind(StrEnum):
    WHOLE = "whole"
    TEXT = "text"
    #: A list of short words, kept in order and deduped ignoring case.
    WORDS = "words"
    CHOICE = "choice"
    #: A list of records, each with the field's `subfields`; stored as a JSON string.
    RECORDS = "records"


@dataclass(frozen=True)
class SheetField:
    """One thing a character sheet holds. `backend.system.sheet` checks values against it."""

    name: str
    label: str
    kind: FieldKind
    group: str
    default: object = None
    min: int | None = None
    max: int | None = None
    #: Text and words: the longest one. Records: the most there may be.
    max_len: int | None = None
    #: Whether the GM may change it during play (HP, yes; One Unique Thing, no).
    in_play: bool = False
    choices: tuple[str, ...] = ()
    subfields: tuple[SheetField, ...] = ()
    #: Said instead of the generic message when a number is out of range.
    refusal: str = ""
    #: A word list's suggestions: "conditions" offers the system's `CONDITIONS`.
    vocabulary: str = ""


@dataclass(frozen=True)
class Escalation:
    """A battle die: its value in round one, its rise a round, its cap."""
    start: int
    step: int
    cap: int


@dataclass(frozen=True)
class Positioning:
    """Range words from the hero, nearest first; the nearest is engagement, a link between
    two combatants. `leave_check` is the roll that leaves engagement; `bloodied` is the
    word for a foe hurt enough that a coward flees."""

    ranges: tuple[str, ...]
    leave_check: str
    bloodied: str

    @property
    def engaged(self) -> str:
        return self.ranges[0]

    @property
    def apart(self) -> tuple[str, ...]:
        return self.ranges[1:]


@runtime_checkable
class GameSystem(Protocol):
    KEY: str
    NAME: str
    RULE_DOCUMENTS: dict[str, RuleDocument]
    SHEET_FIELDS: tuple[SheetField, ...]
    CONDITIONS: tuple[str, ...]
    DM_PROMPT: str
    ESCALATION: Escalation | None

    def edition_label(self, edition: str) -> str: ...

    def needs_ok(self, field: str, before: object, after: object) -> str:
        """Why a GM change waits for the player's OK (a death), or ""."""

    def status_labels(self, sheet: Mapping[str, Any]) -> list[str]:
        """States the system derives from a decoded sheet, as words (13th Age: staggered)."""


@runtime_checkable
class FoeSystem(GameSystem, Protocol):
    """A system that resolves foe attacks from plain stat-block data, so callers never
    import its monster types: it finds a block, reads the hero's defense, turns a result
    into sheet changes, keeps a foe's hit points (and a mob's pool), counts limited uses,
    and audits a logged attack against its own roll."""

    def resolve_foe_attack(
        self,
        foe: Mapping[str, Any],
        attack: str,
        target_defense: int,
        *,
        rng: random.Random | None = None,
    ) -> Any: ...

    def find_foe(self, name: str) -> dict[str, Any]:
        """A stat block from the system's local bestiary, or ValueError."""

    def hero_defense(self, sheet: Mapping[str, Any], defense: str) -> int: ...

    def foe_attack_changes(self, sheet: Mapping[str, Any], result: Any) -> list[dict[str, Any]]:
        """The sheet changes a resolved attack makes, as `change_sheet` entries."""

    def new_foe(self, block: Mapping[str, Any], *, count: int = 1,
                extras: bool = False) -> dict[str, Any]: ...

    def hurt_foe(self, state: Mapping[str, Any], amount: int) -> dict[str, Any]: ...

    def foe_limit(self, limited_use: str | None) -> tuple[int, str] | None: ...

    def foe_role(self, block: Mapping[str, Any]) -> str: ...

    def audit_foe_attack(self, block: Mapping[str, Any], record: Mapping[str, Any],
                         sheet: Mapping[str, Any] | None = None) -> list[str]: ...

    def describe_foe(self, name: str, block: Mapping[str, Any], state: Mapping[str, Any],
                     used: Mapping[str, int]) -> list[str]: ...


@runtime_checkable
class SampleSystem(GameSystem, Protocol):
    """A system that ships an invented, filled sheet for seeded screens and flow walks."""

    SAMPLE_SHEET: Mapping[str, object]


@runtime_checkable
class PositionSystem(GameSystem, Protocol):
    """A system with a position board: its range words, each combatant role with one line
    of guidance, and each intent a foe logs with a move, with the actions it may go with."""

    POSITIONING: Positioning
    ROLES: Mapping[str, str]
    INTENTS: Mapping[str, tuple[str, ...]]


def system_keys() -> tuple[str, ...]:
    return tuple(_MODULES)


def get_system(key: str) -> GameSystem:
    if key not in _MODULES:
        known = ", ".join(sorted(system_keys()))
        raise ValueError(f"unknown game system {key!r}; known systems: {known}")
    return cast(GameSystem, importlib.import_module(_MODULES[key]))


def get_foe_system(key: str) -> FoeSystem:
    system = get_system(key)
    if not isinstance(system, FoeSystem):
        raise ValueError(f"game system {key!r} has no foe rules yet")
    return system


def get_position_system(key: str) -> PositionSystem:
    system = get_system(key)
    if not isinstance(system, PositionSystem):
        raise ValueError(f"{system.NAME} has no positioning yet, so its battles have no board")
    return system
