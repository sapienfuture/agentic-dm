"""Game systems. A campaign names one by key; everything specific to a system lives in
its own module here, so no other package hard-codes a rule set.

Each module offers `KEY`, `NAME`, `RULE_DOCUMENTS` and `edition_label(edition)`. They are
loaded by name on first use, so this package never imports the modules that import it.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Protocol, cast, runtime_checkable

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


@runtime_checkable
class GameSystem(Protocol):
    KEY: str
    NAME: str
    RULE_DOCUMENTS: dict[str, RuleDocument]

    def edition_label(self, edition: str) -> str: ...


def system_keys() -> tuple[str, ...]:
    return tuple(_MODULES)


def get_system(key: str) -> GameSystem:
    if key not in _MODULES:
        known = ", ".join(sorted(system_keys()))
        raise ValueError(f"unknown game system {key!r}; known systems: {known}")
    return cast(GameSystem, importlib.import_module(_MODULES[key]))
