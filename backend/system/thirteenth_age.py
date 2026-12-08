"""13th Age 2nd Edition: its rule documents and edition.

Both books are private drafts the owner supplies under data/, so nothing here names a
download or a checksum, and their text never enters git. `backend/canon/outline.py` reads them.
"""

from __future__ import annotations

from pathlib import Path

from backend.canon.outline import ChapterSpan, OutlineSpec
from backend.system import RuleDocument

KEY = "13th-age-2e"
#: The hand-written rules eval, scored on Seth's machine (the books never reach CI).
EVAL_QUESTIONS = Path("evals/rules-questions-13th-age.yaml")
NAME = "13th Age 2nd Edition"

#: The May 2025 playtest drafts.
EDITION = "2e-draft-2025-05"
EDITION_LABELS = {EDITION: "2nd Edition draft (May 2025)"}


def edition_label(edition: str) -> str:
    return EDITION_LABELS[edition]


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
