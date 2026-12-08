"""Reading the SRD, which does not need a model to be understood.

The SRD is a text-layer PDF whose every entry is a heading, so the rule is
STATED (`ENTRIES`), not inferred, and costs nothing. Footers and page numbers
are dropped by font and size, and the drops are counted: silent filtering hides defects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: Typesetting whitespace between words: tab, CR, space, non-breaking space.
SPACING = re.compile(r"[\t\r\u00a0 ]+")

#: The typesetter leaves several hyphen characters where one belongs, so
#: "3rd-level" fails to match. Soft hyphens are deleted; the others become `-`.
SOFT_HYPHEN = "\u00ad"
HYPHENS = re.compile("[\u2010\u2011\u2012\u2013]")

#: Curly quotes folded to straight ones, as `spine.fold_apostrophe` does.
CURLY = {"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'}


@dataclass(frozen=True)
class Span:
    """One run of text with the font that drew it."""

    text: str
    font: str
    size: float
    page: int


@dataclass
class Entry:
    """One thing the SRD defines, and the prose defining it."""

    name: str
    kind: str
    chapter: str
    page: int
    text: str = ""


@dataclass
class Report:
    """What came out, and what did not."""

    entries: list[Entry] = field(default_factory=list)
    chapters: list[str] = field(default_factory=list)
    dropped_footers: int = 0
    dropped_page_numbers: int = 0
    #: Headings in an entry-bearing chapter at the wrong level to be an entry,
    #: counted so a formatting change shows as a number, not silence.
    passed_over: int = 0


@dataclass(frozen=True)
class Spec:
    """Where a chapter keeps its entries, and what they are."""

    kind: str
    #: The level-2 section the entries sit under; empty means the whole chapter.
    #: Required where it exists: `Spellcasting` opens with casting rules set at
    #: a spell name's level.
    under: tuple[str, ...] = ()
    #: A prefix the open container must start with (`Monsters (A)`..`(Z)`); it
    #: keeps the opening tables, captioned in the stat-block face, out of monsters.
    under_prefix: str = ""
    #: The heading level, for chapters set as prose.
    level: int = 4
    #: True where an entry is a stat block rather than a heading.
    statblock: bool = False


@dataclass(frozen=True)
class DocSpec:
    """How one SRD PDF is typeset, measured off the file."""

    ladder: dict[float, int]
    heading_font: str
    page_number_size: float
    footer_fonts: tuple[str, ...]
    entries: dict[str, Spec]
    footer_size: float | None = None
    statblock_font: str = "Calibri-Bold"
    statblock_size: float = 12.0
    #: The heading face also sets table heads: drop only the page number.
    keep_other_heading_font: bool = False
    #: Face-name marker of small-caps runs (`A`+`cid` is one word), merged first.
    small_caps_marker: str = ""


#: A table, not a heuristic: guessing "the deepest heading" breaks when a
#: heading is added. Labels are `EntityType` members.
SRD51_ENTRIES: dict[str, Spec] = {
    "Spellcasting": Spec("SPELL", under=("Spell Descriptions",), level=4),
    "Magic Items": Spec("ITEM", under=("Magic Items A-Z",), level=4),
    "Appendix PH-A: Conditions": Spec("RULE", level=4),
    "Monsters": Spec("MONSTER", statblock=True, under_prefix="Monsters ("),
    "Appendix MM-A: Miscellaneous Creatures": Spec("MONSTER", statblock=True),
    "Appendix MM-B: Nonplayer Characters": Spec("MONSTER", statblock=True),
}


#: The 2014 SRD 5.1. Measured off the file: `GillSans-SemiBold` at four sizes
#: carries every heading.
SRD51 = DocSpec(
    ladder={25.9: 1, 18.0: 2, 13.9: 3, 12.0: 4},
    heading_font="GillSans",
    page_number_size=10.8,
    footer_fonts=("Calibri-Italic",),
    entries=SRD51_ENTRIES,
)


def clean(text: str) -> str:
    """One space between words and one hyphen between syllables, so searches match."""
    text = text.replace(SOFT_HYPHEN, "")
    text = HYPHENS.sub("-", text)
    for odd, plain in CURLY.items():
        text = text.replace(odd, plain)
    # A hyphen followed by its replacements (`3rd---level`) collapses to one.
    text = re.sub(r"-{2,}", "-", text)
    return SPACING.sub(" ", text).strip()


def is_heading(span: Span, spec: DocSpec = SRD51) -> int:
    """The heading level of this span, or 0.

    Page numbers share the heading face, so they are excluded by size.
    """
    if spec.heading_font not in span.font:
        return 0
    if abs(span.size - spec.page_number_size) < 0.2:
        return 0
    for size, level in spec.ladder.items():
        if abs(span.size - size) < 0.2:
            return level
    return 0


def _is_footer(span: Span, spec: DocSpec) -> bool:
    # 5.2's footer face name is a prefix of its heading face's, which is never a footer.
    if spec.heading_font in span.font:
        return False
    if not any(f in span.font for f in spec.footer_fonts):
        return False
    return spec.footer_size is None or abs(span.size - spec.footer_size) < 0.2


def _is_statblock_name(span: Span, chapter_spec: Spec | None, spec: DocSpec) -> bool:
    return bool(
        chapter_spec and chapter_spec.statblock and spec.statblock_font in span.font
        and abs(span.size - spec.statblock_size) < 0.2)


def merge_small_caps(spans: list[Span], marker: str) -> list[Span]:
    """One span per run of small-caps text, a space before each capital after a small letter."""
    merged: list[Span] = []
    previous: Span | None = None
    for span in spans:
        if marker not in span.font:
            merged.append(span)
            previous = None
        elif previous is not None and previous.page == span.page:
            gap = " " if span.size > previous.size else ""
            merged[-1] = Span(f"{merged[-1].text}{gap}{span.text}", span.font,
                              max(merged[-1].size, span.size), span.page)
            previous = span
        else:
            merged.append(span)
            previous = span
    return merged


def read_spans(spans: list[Span], spec: DocSpec = SRD51) -> Report:
    """Everything the SRD defines, with the prose that defines it.

    A heading wrapped across two lines is one heading.
    """
    if spec.small_caps_marker:
        spans = merge_small_caps(spans, spec.small_caps_marker)
    report = Report()
    chapter = ""
    #: The level-2 heading currently open, which is what `Spec.under` names.
    container = ""
    current: Entry | None = None
    pending_level = 0
    pending_page = 0
    pending_statblock = False

    for span in spans:
        text = clean(span.text)
        if not text:
            continue
        if _is_footer(span, spec):
            report.dropped_footers += 1
            continue

        chapter_spec = spec.entries.get(chapter)

        # A stat block names itself in its own face: found by font, not level.
        # Before the page number: 5.2 sets both in one face.
        if _is_statblock_name(span, chapter_spec, spec):
            if (chapter_spec.under_prefix
                    and not container.startswith(chapter_spec.under_prefix)):
                report.passed_over += 1
                continue
            if current is not None and current.name == text:
                continue
            if (pending_statblock and current is not None
                    and current.page == span.page):
                current.name = f"{current.name} {text}"
                continue
            current = Entry(name=text, kind=chapter_spec.kind, chapter=chapter,
                            page=span.page)
            report.entries.append(current)
            pending_level = 0
            pending_statblock = True
            continue
        pending_statblock = False

        level = is_heading(span, spec)
        if level == 0 and spec.heading_font in span.font and (
                not spec.keep_other_heading_font
                or abs(span.size - spec.page_number_size) < 0.2):
            report.dropped_page_numbers += 1
            continue

        if level == 0:
            if current is not None:
                current.text = f"{current.text} {text}".strip()
            pending_level = 0
            continue

        # A CONTINUATION: the same level twice running with no prose between,
        # on the same page (a wrapped line), so a long name is not split in two.
        if level == pending_level and span.page == pending_page:
            if level == 1 and report.chapters:
                report.chapters[-1] = f"{report.chapters[-1]} {text}"
                chapter = report.chapters[-1]
            elif current is not None and not current.text:
                current.name = f"{current.name} {text}"
            elif level == 2:
                container = f"{container} {text}"
            continue

        pending_level, pending_page = level, span.page

        if level == 1:
            chapter, container, current = text, "", None
            report.chapters.append(text)
            continue

        if level == 2:
            container, current = text, None
            continue

        if (chapter_spec and not chapter_spec.statblock
                and level == chapter_spec.level):
            # The container is the gate: casting rules must not become spells.
            if chapter_spec.under and container not in chapter_spec.under:
                report.passed_over += 1
                continue
            current = Entry(name=text, kind=chapter_spec.kind, chapter=chapter,
                            page=span.page)
            report.entries.append(current)
            continue

        if current is not None:
            # Deeper than an entry, so part of it ("At Higher Levels", "Actions").
            current.text = f"{current.text} {text}.".strip()
        elif chapter_spec:
            report.passed_over += 1

    return report


def read(path, spec: DocSpec = SRD51) -> Report:
    """Read the PDF. The only part that touches a file."""
    import pymupdf

    spans: list[Span] = []
    with pymupdf.open(path) as document:
        for number, page in enumerate(document, 1):
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        spans.append(Span(
                            text=span["text"], font=span["font"],
                            size=round(span["size"], 1), page=number))
    return read_spans(spans, spec)
