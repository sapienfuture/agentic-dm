"""Read the GM's Guide monster pages into lines and stat bars, column by column.

A page is cropped into its left and right column by position, not by `pdftotext -layout`.
Names are 16 pt, body 9 pt, and the AC/PD/MD/HP bar is 12 pt with the book's own baseline
in 6.5 pt beside each printed value. Nothing here knows what a monster is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pymupdf

NAME_SIZE = (15.0, 17.0)  # a stat block's name; the group headings are bigger
_BAR_SIZE = (11.0, 13.0)
_PAGE_TOP = 66.0  # running heads sit above this
_PAGE_MID = 306.0
_FULL_WIDTH = 350.0


@dataclass
class Line:
    text: str
    x0: float
    y0: float
    size: float
    page: int
    col: int  # 0 left, 1 right
    indent: float = 0.0


@dataclass
class Bar:
    """The stat bar closing a block: the book's own baseline (small) beside the printed value."""

    ac: int
    pd: int
    md: int
    hp: int
    base: tuple[int, int, int, int]
    page: int
    col: int


# --- reading the PDF into lines -------------------------------------------------------------


def stream(doc: pymupdf.Document, pages: range) -> list[Line | Bar]:
    """Every line and stat bar of `pages` in reading order: left column, then right."""
    out: list[Line | Bar] = []
    for number in pages:
        out.extend(_page_items(doc[number], number))
    return out


def _page_items(page: pymupdf.Page, number: int) -> list[Line | Bar]:
    lines: list[Line] = []
    bar_lines: list[tuple[float, float, float, float, list[dict]]] = []
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for ln in block["lines"]:
            spans = [s for s in ln["spans"] if s["text"].strip()]
            x0, y0, x1, _y1 = ln["bbox"]
            if not spans or y0 < _PAGE_TOP:
                continue
            if _is_bar_line(spans):
                bar_lines.append((x0, y0, x1, _y1, spans))
                continue
            if x1 - x0 > _FULL_WIDTH:
                continue
            col = 0 if (x0 + x1) / 2 < _PAGE_MID else 1
            text = "".join(s["text"] for s in ln["spans"]).strip()
            lines.append(Line(text, x0, y0, max(s["size"] for s in spans), number, col))
    lines = _merge_rows(lines)
    for col in (0, 1):  # each column's left edge, from body-size lines
        body = [ln for ln in lines if ln.col == col and 8.0 <= ln.size <= 10.0]
        if body:
            edge = min(ln.x0 for ln in body)
            for ln in lines:
                if ln.col == col:
                    ln.indent = ln.x0 - edge
    items: list[tuple[int, float, Line | Bar]] = [(ln.col, ln.y0, ln) for ln in lines]
    for y, bar in _bars(bar_lines, number):
        items.append((bar.col, y, bar))
    items.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in items]


def _is_bar_line(spans: list[dict]) -> bool:
    """A line of the AC/PD/MD/HP bar: a 12 pt label, or a lone 12 pt number under one."""
    first = spans[0]["text"].strip()
    if spans[0]["size"] < 8:  # the book's small baseline number, sometimes its own line
        return all(s["text"].strip().isdigit() for s in spans)
    big = _BAR_SIZE[0] <= spans[0]["size"] <= _BAR_SIZE[1]
    return big and (first in ("AC", "PD", "MD", "HP") or first.isdigit())


def _numbers(spans: list[dict]) -> tuple[list[int], list[int]]:
    """(small baseline numbers, big printed numbers) of a bar line, in order."""
    small: list[int] = []
    big: list[int] = []
    for s in spans:
        for n in re.findall(r"\d+", s["text"]):
            (small if s["size"] < 8 else big).append(int(n))
    return small, big


def _bars(bar_lines: list, number: int) -> list[tuple[float, Bar]]:
    """Group the bar's lines into AC/PD/MD/HP and read the small baseline and printed value."""
    found: list[tuple[float, Bar]] = []
    labelled = [bl for bl in bar_lines if bl[4][0]["text"].strip() == "AC"]
    for ac in labelled:
        ax0, ay0 = ac[0], ac[1]
        left = ax0 < _PAGE_MID
        mine = [
            bl for bl in bar_lines
            if ax0 - 3 <= bl[0] <= ax0 + 60 and ay0 - 6 <= bl[1] <= ay0 + 45
            and bl[4][0]["text"].strip() != "HP"
        ]  # fmt: skip
        hps = [
            bl for bl in bar_lines
            if bl[4][0]["text"].strip() == "HP" and ay0 - 8 <= bl[1] <= ay0 + 45
            and bl[0] > ax0 + 20 and (bl[0] < _PAGE_MID) == left
        ]  # fmt: skip
        if not hps:
            continue
        hp = min(hps, key=lambda bl: abs(bl[1] - ay0))
        small: list[int] = []
        big: list[int] = []
        for bl in sorted(mine, key=lambda bl: (round(bl[1]), bl[0])):
            sm, bg = _numbers(bl[4])
            small += sm
            big += bg
        hsm: list[int] = []
        hbg: list[int] = []
        for bl in bar_lines:  # the HP label plus its numbers, which may be lines of their own
            if hp[0] - 3 <= bl[0] <= hp[0] + 60 and hp[1] - 6 <= bl[1] <= hp[1] + 8:
                sm, bg = _numbers(bl[4])
                hsm += sm
                hbg += bg
        if len(small) != 3 or len(big) != 3 or len(hsm) != 1 or len(hbg) != 1:
            continue
        bar = Bar(
            ac=big[0], pd=big[1], md=big[2], hp=hbg[0],
            base=(small[0], small[1], small[2], hsm[0]), page=number, col=0 if left else 1,
        )  # fmt: skip
        found.append((ay0, bar))
    return found


def _merge_rows(lines: list[Line]) -> list[Line]:
    """Join pieces of one printed row that the PDF split into separate lines or blocks."""
    merged: list[Line] = []
    for ln in sorted(lines, key=lambda ln: (ln.col, round(ln.y0 / 3), ln.x0)):
        last = merged[-1] if merged else None
        if last and last.col == ln.col and abs(last.y0 - ln.y0) < 3 and ln.x0 >= last.x0:
            last.text = (
                f"{last.text} {ln.text}".strip()
                if not last.text.endswith("\u2014")
                else last.text + ln.text
            )
            last.size = (
                max(last.size, ln.size)
                if last.size >= 15 or ln.size >= 15
                else min(last.size, ln.size)
            )
        else:
            merged.append(ln)
    return merged
