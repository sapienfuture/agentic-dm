"""Reading a book whose every heading is an entry, with no model.

13th Age sets a heading ladder in two faces and runs its prose under them, so each
heading is a named entry holding the prose up to the next heading. Chapters come
from a measured page table (`OutlineSpec.chapters`): the printed titles repeat and
drop caps break them, so the page is the stable fact. Drops are counted so a
formatting change shows as a number.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.canon.assembler import slugify
from backend.canon.srd import Entry, Report, Span, clean


@dataclass(frozen=True)
class Line:
    """One typeset line: where it sits and the runs that drew it."""

    page: int
    y: float
    spans: tuple[Span, ...]


@dataclass(frozen=True)
class ChapterSpan:
    """A chapter and the first PDF page it is on; it runs to the next one's page."""

    title: str
    first_page: int
    kind: str = "RULE"


@dataclass(frozen=True)
class OutlineSpec:
    """How one book is typeset, measured off the file."""

    chapters: tuple[ChapterSpan, ...]
    #: The first PDF page past the last chapter (appendices, index).
    end_page: int
    #: (exact face name, size) pairs that are headings; each starts an entry.
    headings: tuple[tuple[str, float], ...]
    #: Lines above this are the running header.
    header_y: float = 60.0
    #: Faces that are page furniture (folios, footers).
    drop_fonts: tuple[str, ...] = ()


def _is_heading(span: Span, spec: OutlineSpec) -> bool:
    return any(span.font == font and abs(span.size - size) < 0.2
               for font, size in spec.headings)


def _chapter_at(page: int, spec: OutlineSpec) -> ChapterSpan | None:
    found = None
    for chapter in spec.chapters:
        if chapter.first_page <= page:
            found = chapter
    return found


@dataclass
class _Open:
    entry: Entry
    style: tuple[str, float]
    last_text: str
    wrapping: bool = True


def read_lines(lines: list[Line], spec: OutlineSpec) -> Report:
    """Every heading with the prose under it, in reading order."""
    report = Report(chapters=[c.title for c in spec.chapters])
    first = spec.chapters[0].first_page
    current: _Open | None = None

    for ln in lines:
        if ln.page < first or ln.page >= spec.end_page:
            continue
        spans = [s for s in ln.spans if clean(s.text)]
        if not spans:
            continue
        if ln.y < spec.header_y or any(
                d in s.font for s in spans for d in spec.drop_fonts):
            report.dropped_footers += 1
            continue
        chapter = _chapter_at(ln.page, spec)
        if chapter is None:
            continue

        head = []
        for s in spans:
            if not _is_heading(s, spec):
                break
            head.append(s)
        if head:
            text = clean("".join(s.text for s in head))
            style = (head[0].font, head[0].size)
            if (current is not None and current.wrapping
                    and current.style == style
                    and current.entry.page == ln.page):
                # A wrapped heading; a drop cap leaves the tail of the line above.
                if not current.last_text.endswith(text) or text == current.last_text:
                    current.entry.name = f"{current.entry.name} {text}"
                current.last_text = text
            else:
                current = _Open(Entry(name=text, kind=chapter.kind, chapter=chapter.title,
                                      page=ln.page), style, text)
                report.entries.append(current.entry)
            rest = spans[len(head):]
        else:
            rest = spans
        if rest:
            if current is not None:
                current.wrapping = False
                prose = clean("".join(s.text for s in rest))
                current.entry.text = f"{current.entry.text} {prose}".strip()
            else:
                report.passed_over += 1

    # The chapter's own title is not an entry; its opening prose goes with it.
    report.entries = [
        e for e in report.entries
        if not (slugify(e.name) == slugify(e.chapter)
                and e.page == _chapter_start(e.chapter, spec))
    ]
    return report


def _chapter_start(title: str, spec: OutlineSpec) -> int:
    return next(c.first_page for c in spec.chapters if c.title == title)


def read(path, spec: OutlineSpec) -> Report:
    """Read the PDF. The only part that touches a file."""
    import pymupdf

    lines: list[Line] = []
    with pymupdf.open(path) as document:
        for number, page in enumerate(document, 1):
            for block in page.get_text("dict")["blocks"]:
                for raw in block.get("lines", []):
                    spans = tuple(Span(text=s["text"], font=s["font"],
                                       size=round(s["size"], 1), page=number)
                                  for s in raw["spans"])
                    lines.append(Line(number, raw["bbox"][1], spans))
    return read_lines(lines, spec)
