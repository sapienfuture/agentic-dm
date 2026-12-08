"""Read the 13th Age 2e bestiary from the GM's Guide PDF into the local monster cache.

    uv run python -m backend.scripts.read_bestiary /path/to/GMs-Guide.pdf

Free and local: no model, no network. It reads the chapter's two-column pages with
pymupdf (columns are split by position, not by `pdftotext -layout`), builds each stat
block in the shape of `backend/system/thirteenth_age_monsters.Monster`, and writes the
gitignored cache `data/13th-age-2e/monsters.json`. Then it prints a coverage report:
stat blocks found, read cleanly, within the chapter's Baseline Stats tables, and the
monsters it could not read, by name, to type in by hand.

Book text only ever goes to the cache under `data/`; the report prints names and numbers.
The PDF is never copied into the repo.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf

from backend.system.thirteenth_age_monsters import Monster

CACHE_PATH = Path(__file__).resolve().parents[2] / "data" / "13th-age-2e" / "monsters.json"

#: How far a printed stat may sit from the Baseline Stats table and still count as "within".
#: The book says it tinkers with the baselines in every design, so this is a band, not equality.
DEFENSE_BAND = 3  # AC, PD, MD, in points
ATTACK_BAND = 3  # attack bonus, in points
HP_BAND = 0.5  # HP, as a fraction of the baseline

_NAME_SIZE = (15.0, 17.0)  # a stat block's name; the group headings are bigger
_BAR_SIZE = (11.0, 13.0)
_PAGE_TOP = 66.0  # running heads sit above this
_PAGE_MID = 306.0
_FULL_WIDTH = 350.0
_INDENT = 3.0  # a line this far right of the column edge continues the paragraph above

_LEVEL = re.compile(r"^(\d+)(?:st|nd|rd|th)\s+level\s+(.*?)\s*((?:\[[^\]]*\]\s*)*)$")
_STRENGTHS = {
    "mook": "mook",
    "weakling": "weakling",
    "elite": "elite",
    "double-strength": "double",
    "triple-strength": "triple",
}
_ATTACK = re.compile(
    r"^(?:(?P<prefix>Ranged|CQ|Close|Melee|C|R)(?:\s*\([^)]*\))?:\s*)?(?P<name>.+?)\s+"
    r"(?P<bonus>[+\u2212-]\d+)\s+vs\.\s+(?P<defense>AC|PD|MD|the lower of PD and MD)"
    r"(?P<paren>[^\u2014]*?)\s*\u2014\s*(?P<rest>.*)$"
)
_DAMAGE = re.compile(
    r"^(?P<dice>\d+(?:d\d+)?(?:\+\d+(?:d\d+)?)*)\s+(?:[a-z]+\s+)?damage\b[.,]?\s*(?P<more>.*)$"
)
_TRIGGER_LEAD = re.compile(r"^(Natural\s|Miss:|Any hit|Hit:|Limited use)")
_NATURAL = re.compile(
    r"^Natural\s+(?P<which>\d+\s*\+|\d+\s*[\u2013\u2014-]\s*\d+|\d+"
    r"|(?:even|odd) hit or miss|(?:even|odd) (?:hit|miss))\s*:\s*(?P<text>.*)$",
    re.IGNORECASE,
)
_ONGOING = re.compile(r"(\d+) ongoing [a-z]+ damage", re.IGNORECASE)
_SAVE = re.compile(r"\((easy|normal|hard) save", re.IGNORECASE)
_CONDITIONS = (
    "dazed", "weakened", "stuck", "vulnerable", "hampered", "stunned", "confused",
    "fear", "paralyzed", "blinded", "deafened", "helpless",
)  # fmt: skip
_ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)$")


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


@dataclass
class Draft:
    """A stat block being collected from the stream of lines."""

    name: str
    level_line: str
    page: int
    initiative: int | None = None
    body: list[Line] = field(default_factory=list)


@dataclass
class Read:
    monster: Monster | None
    name: str
    page: int
    problems: list[str]
    within: bool | None = None  # None: not checked (no baseline row, or not read)
    deviations: list[str] = field(default_factory=list)


# --- reading the PDF into lines -------------------------------------------------------------


def _stream(doc: pymupdf.Document, pages: range) -> list[Line | Bar]:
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


# --- building monsters ---------------------------------------------------------------------


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _join(lines: list[str]) -> str:
    text = ""
    for part in lines:
        part = part.strip()
        if text.endswith("-") and part[:1].islower():
            text += part
        else:
            text += (" " if text else "") + part
    return _clean(text)


def _paragraphs(body: list[Line]) -> list[list[Line]]:
    paragraphs: list[list[Line]] = []
    for ln in body:
        starts = ln.indent <= _INDENT or (
            ln.indent <= 14 and _TRIGGER_LEAD.match(ln.text) and paragraphs
        )
        if starts or not paragraphs:
            paragraphs.append([ln])
        else:
            paragraphs[-1].append(ln)
    return paragraphs


def _int(text: str) -> int:
    return int(text.replace("−", "-"))


def _trigger(text: str) -> dict[str, Any] | list[dict[str, Any]] | None:
    m = _NATURAL.match(text)
    if not m:
        return None
    which = (
        re.sub(r"\s+", "", m["which"].lower()) if m["which"][0].isdigit() else m["which"].lower()
    )
    rest = _clean(m["text"])
    effects = _effects(rest)
    base: dict[str, Any] = {"text": rest, "effects": effects}
    if which.endswith("+"):
        return {"kind": "natural_at_least", "n": int(which[:-1]), **base}
    if re.fullmatch(r"\d+[–—-]\d+", which):
        low, high = re.split(r"[–—-]", which)
        return {"kind": "natural_range", "low": int(low), "high": int(high), **base}
    if which.isdigit():
        n = int(which)
        if n == 20:
            return {"kind": "natural_20", **base}
        if n == 1:
            return {"kind": "natural_1", **base}
        return {"kind": "natural_range", "low": n, "high": n, **base}
    if which == "even hit or miss":
        return [{"kind": "even_hit", **base}, {"kind": "even_miss", **base}]
    if which == "odd hit or miss":
        return [{"kind": "odd_hit", **base}, {"kind": "odd_miss", **base}]
    return {"kind": which.replace(" ", "_"), **base}


def _effects(text: str) -> list[dict[str, Any]]:
    """Effects code can apply: ongoing damage and named conditions, each with its save."""
    save_m = _SAVE.search(text)
    save = save_m.group(1).lower() if save_m else None
    effects: list[dict[str, Any]] = []
    for m in _ONGOING.finditer(text):
        effects.append({"kind": "ongoing", "amount": int(m.group(1)), "save": save})
    lowered = text.lower()
    for cond in _CONDITIONS:
        if re.search(rf"\b(?:is|are|be|becomes?|and)\s+(?:\w+\s+and\s+)?{cond}\b", lowered):
            effects.append({"kind": "condition", "condition": cond, "save": save})
    return effects


def _build_attack(paragraph: list[Line], extra: list[str]) -> dict[str, Any] | None:
    """One attack paragraph and the trigger paragraphs under it, or None if it isn't one."""
    head = _join([ln.text for ln in paragraph])
    m = _ATTACK.match(head)
    if not m:
        return None
    paren = m["paren"].strip()
    if m["defense"] not in ("AC", "PD", "MD"):
        return {"unmodeled": f"{m['name']}: aims at {m['defense']}"}
    attack: dict[str, Any] = {
        "name": _clean(m["name"]).rstrip(":"),
        "bonus": _int(m["bonus"]),
        "defense": m["defense"],
        "hit_damage": "0",
        "reach": "ranged" if (m["prefix"] or "").lower() in ("ranged", "r") else "close",
        "quick_action": "quick action" in paren.lower(),
    }
    if paren and "quick action" not in paren.lower():
        extra.append(f"{attack['name']}: {paren.strip().strip('()')}")
    rest = _clean(m["rest"])
    dm = _DAMAGE.match(rest)
    if dm:
        attack["hit_damage"] = dm["dice"]
        rest = dm["more"].lstrip(", ").strip()
        rest = re.sub(r"^and\s+", "", rest)
    if not dm and re.search(r"\bdamage\b", rest):
        # damage the pattern can't read (two attacks in one, a conditional): never guess 0
        return {"unmodeled": f"{attack['name']}: damage not in the usual form"}
    if rest:
        extra.append(f"{attack['name']}: {rest}")
    return attack


def _assemble(draft: Draft, bar: Bar | None) -> Read:
    problems: list[str] = []
    m = _LEVEL.match(draft.level_line)
    if not m:
        return Read(None, draft.name, draft.page, ["level line"])
    level = int(m.group(1))
    words = m.group(2).lower()
    tags = tuple(t for t in re.findall(r"\[([^\]]*)\]", m.group(3)))
    tag_words = tuple(w for tag in tags for w in tag.split())
    strength = "normal"
    for word, value in _STRENGTHS.items():
        if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", words):
            strength = value
            break
    role = (
        _clean(re.sub(r"\b(?:mook|weakling|elite|double-strength|triple-strength)\b", "", words))
        or "troop"
    )
    size = next((w.lower() for w in tag_words if w in ("Large", "Huge", "Small", "Tiny")), "normal")
    if draft.initiative is None:
        problems.append("initiative")
    if bar is None:
        problems.append("stat bar")

    attacks: list[dict[str, Any]] = []
    specials: list[str] = []
    nastier: list[str] = []
    current: dict[str, Any] | None = None
    in_nastier = False
    for para in _paragraphs(draft.body):
        text = _join([ln.text for ln in para])
        if re.fullmatch(r"Nastier Specials?:?", text, re.IGNORECASE):
            in_nastier = True
            current = None
            continue
        if in_nastier:
            nastier.append(text)
            continue
        attack = _build_attack(para, specials)
        if attack is not None and "unmodeled" in attack:
            problems.append(f"attack needs hand typing: {attack['unmodeled']}")
            current = None
            continue
        if attack is not None:
            attack["triggers"] = []
            attacks.append(attack)
            current = attack
            continue
        if "vs." in text and "—" in text and re.search(r"[+−-]\d+\s+vs\.", text):
            problems.append("an attack line did not match the book's pattern")
            current = None
            continue
        trig = _trigger(text) if current is not None else None
        if trig is not None and current is not None:
            current["triggers"].extend(trig if isinstance(trig, list) else [trig])
            continue
        if current is not None and para[0].indent > _INDENT:
            miss = re.match(r"^Miss:\s*(.*)$", text)
            if miss:
                dm = _DAMAGE.match(_clean(miss.group(1)))
                if dm:
                    current["miss_damage"] = dm["dice"]
                    if dm["more"]:
                        specials.append(f"{current['name']} miss: {dm['more']}")
                else:
                    specials.append(f"{current['name']} miss: {_clean(miss.group(1))}")
                continue
            limited = re.match(r"^Limited use:\s*(.*)$", text)
            if limited:
                rate = re.match(r"\d+/\w+", limited.group(1))
                current["limited_use"] = (
                    rate.group() if rate else limited.group(1).split(".")[0].strip()
                )
                continue
            specials.append(f"{current['name']}: {text}")
            continue
        current = None
        specials.append(text)

    if not attacks:
        problems.append("no attacks")
    if problems or bar is None or draft.initiative is None or not draft.name:
        if not draft.name:
            problems.append("name")
        return Read(None, draft.name or f"(unnamed, page {draft.page + 1})", draft.page, problems)

    monster = Monster.from_dict(
        {
            "name": draft.name,
            "level": level,
            "role": role,
            "strength": strength,
            "initiative": draft.initiative,
            "ac": bar.ac,
            "pd": bar.pd,
            "md": bar.md,
            "hp": bar.hp,
            "tags": list(tag_words),
            "size": size,
            "mook": strength == "mook",
            "attacks": attacks,
            "specials": specials,
            "nastier_specials": nastier,
        }
    )
    return Read(monster, draft.name, draft.page, [])


def read_monsters(doc: pymupdf.Document, pages: range) -> list[Read]:
    reads: list[Read] = []
    name = ""
    draft: Draft | None = None
    for item in _stream(doc, pages):
        if isinstance(item, Bar):
            if draft is not None:
                reads.append(_assemble(draft, item))
                draft = None
            continue
        ln = item
        if draft is None:
            if _NAME_SIZE[0] <= ln.size <= _NAME_SIZE[1]:
                name = _clean(f"{name} {ln.text}") if name and name.endswith("-") else ln.text
                continue
            m = _LEVEL.match(ln.text)
            if m and ln.size < 10:
                draft = Draft(name=name, level_line=ln.text, page=ln.page)
                name = ""
            continue
        init = re.match(r"^Initiative:\s*([+−-]?\d+)", ln.text)
        if init and draft.initiative is None:
            draft.initiative = _int(init.group(1))
            continue
        m = _LEVEL.match(ln.text)
        if m and ln.size < 10 and draft.body and draft.initiative is not None:
            # a new level line before any bar: the last block had no stat bar
            reads.append(_assemble(draft, None))
            draft = Draft(name=name, level_line=ln.text, page=ln.page)
            name = ""
            continue
        if _NAME_SIZE[0] <= ln.size <= _NAME_SIZE[1]:
            name = ln.text  # a name inside a block means the block lost its bar
            reads.append(_assemble(draft, None))
            draft = None
            continue
        draft.body.append(ln)
    if draft is not None:
        reads.append(_assemble(draft, None))
    return reads


# --- the baseline tables -------------------------------------------------------------------


def read_baselines(doc: pymupdf.Document) -> dict[tuple[int, str], dict[str, Any]]:
    """The chapter's Baseline Stats tables: {(level, strength): {attack, hp, ac, pd, md}}."""
    table: dict[tuple[int, str], dict[str, Any]] = {}
    for page in doc:
        text = page.get_text()
        for heading, kind in (
            ("Baseline Stats for Standard Monsters", "standard"),
            ("Baseline Stats for Elite", "elite"),
        ):
            at = text.find(heading)
            if at >= 0:
                end = text.find("Baseline Stats for Elite", at + 1) if kind == "standard" else -1
                _parse_table(text[at : end if end > 0 else None], kind, table)
    return table


def _parse_table(text: str, kind: str, table: dict) -> None:
    tokens = [t.strip() for t in text.splitlines() if t.strip()]
    rows: list[list[str]] = []
    for tok in tokens[1:]:
        if _ORDINAL.match(tok):
            rows.append([tok])
        elif rows:
            rows[-1].append(tok)
    for row in rows:
        level = int(re.match(r"\d+", row[0]).group())  # type: ignore[union-attr]
        cells = row[1:]
        if kind == "standard" and len(cells) >= 10:
            attack, _d, hp, _md, mook_hp, _wd, weak_hp, ac, pdmd, _init = cells[:10]
            pd, md = (int(x) for x in re.findall(r"\d+", pdmd)[:2])
            common = {"attack": _int(attack), "ac": int(ac), "pd": pd, "md": md}
            table[(level, "normal")] = {**common, "hp": int(hp)}
            table[(level, "mook")] = {**common, "hp": int(mook_hp)}
            table[(level, "weakling")] = {**common, "hp": int(weak_hp)}
        elif kind == "elite" and len(cells) >= 10:
            attack, _d, _e, _dd, dbl_hp, _td, tri_hp, ac, pdmd, _init = cells[:10]
            pd, md = (int(x) for x in re.findall(r"\d+", pdmd)[:2])
            common = {"attack": _int(attack), "ac": int(ac), "pd": pd, "md": md}
            for strength, hp in (("double", dbl_hp), ("triple", tri_hp)):
                table[(level, strength)] = {**common, "hp": int(hp)}
            std = table.get((level, "normal"))
            if std:  # the table prints no elite HP; the book's own blocks use 1.5x standard
                table[(level, "elite")] = {**common, "hp": round(std["hp"] * 1.5)}


def check_baseline(monster: Monster, table: dict) -> list[str] | None:
    """Where the monster strays from its baseline row; [] means within; None means no row."""
    row = table.get((monster.level, monster.strength))
    if row is None:
        return None
    off: list[str] = []
    for key in ("ac", "pd", "md"):
        got, want = getattr(monster, key), row[key]
        if key in ("pd", "md"):  # the table's "better, lesser" pair can go either way round
            want_hi, want_lo = (
                (row["pd"], row["md"]) if row["pd"] >= row["md"] else (row["md"], row["pd"])
            )
            if not (want_lo - DEFENSE_BAND <= got <= want_hi + DEFENSE_BAND):
                off.append(f"{key.upper()} {got} vs {want_lo}-{want_hi}")
        elif abs(got - want) > DEFENSE_BAND:
            off.append(f"{key.upper()} {got} vs {want}")
    if abs(monster.hp - row["hp"]) > row["hp"] * HP_BAND:
        off.append(f"HP {monster.hp} vs {row['hp']}")
    for attack in monster.attacks:
        if abs(attack.bonus - row["attack"]) > ATTACK_BAND:
            off.append(f"{attack.name} {attack.bonus:+d} vs {row['attack']:+d}")
    return off


# --- report ----------------------------------------------------------------------------------


def chapter_pages(doc: pymupdf.Document) -> range:
    """The pages of the Monsters chapter: those whose running head says so, first to last."""
    hits = [i for i, p in enumerate(doc) if "GAMEMASTER'S GUIDE: MONSTERS" in p.get_text()[:200]]
    if not hits:
        raise SystemExit(
            "no page with the running head GAMEMASTER'S GUIDE: MONSTERS; is this the GM's Guide?"
        )
    return range(hits[0], hits[-1] + 1)


def run(pdf: Path, out: Path = CACHE_PATH, pages: range | None = None) -> dict[str, Any]:
    doc = pymupdf.open(pdf)
    pages = pages or chapter_pages(doc)
    table = read_baselines(doc)
    reads = read_monsters(doc, pages)
    for r in reads:
        if r.monster is not None:
            r.deviations = check_baseline(r.monster, table) or []
            r.within = None if check_baseline(r.monster, table) is None else not r.deviations
    initiative_lines = sum(doc[i].get_text().count("Initiative:") for i in pages)
    per_page: dict[int, int] = {}
    for r in reads:
        per_page[r.page] = per_page.get(r.page, 0) + 1
    unmatched = [
        i + 1 for i in pages if doc[i].get_text().count("Initiative:") != per_page.get(i, 0)
    ]
    read_ok = [r for r in reads if r.monster is not None]
    within = [r for r in read_ok if r.within]
    outside = [r for r in read_ok if r.within is False]
    unchecked = [r for r in read_ok if r.within is None]
    misses = [r for r in reads if r.monster is None]
    check = [(r.name, "; ".join(r.deviations)) for r in outside]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "monsters": [r.monster.to_dict() for r in read_ok if r.monster],
                "needs_check": [{"name": n, "why": why} for n, why in check],
                "misses": [{"name": r.name, "page": r.page + 1, "why": r.problems} for r in misses],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {
        "initiative_lines": initiative_lines,
        "pages_where_counts_differ": unmatched,
        "found": len(reads),
        "read": len(read_ok),
        "within": len(within),
        "outside": [(r.name, r.deviations) for r in outside],
        "unchecked": [r.name for r in unchecked],
        "misses": [(r.name, r.page + 1, r.problems) for r in misses],
        "wrote": str(out),
    }


def print_report(rep: dict[str, Any]) -> None:
    found, read, within = rep["found"], rep["read"], rep["within"]
    pct = (lambda n: f"{100 * n / found:.0f}%") if found else (lambda n: "-")
    print(f"Initiative lines in the chapter: {rep['initiative_lines']}")
    print(f"Stat blocks found:               {found}")
    if rep["pages_where_counts_differ"]:
        print(
            "  pdf pages whose 'Initiative:' count differs from blocks read: "
            f"{rep['pages_where_counts_differ']}"
        )
    print(f"Read cleanly:                    {read} ({pct(read)})")
    print(f"  within the baseline table:     {within} ({pct(within)})")
    print(f"  outside the baseline table:    {len(rep['outside'])} (check by hand)")
    print(f"  no baseline row for the level: {len(rep['unchecked'])}")
    print(f"Misses, to type in by hand:      {len(rep['misses'])}")
    for name, page, problems in rep["misses"]:
        print(f"  MISS    {name} (pdf page {page}): {', '.join(problems)}")
    for name, dev in rep["outside"]:
        print(f"  OUTSIDE {name}: {'; '.join(dev)}")
    for name in rep["unchecked"]:
        print(f"  NO ROW  {name}")
    print(f"Cache written to {rep['wrote']} (gitignored; never commit it).")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pdf", type=Path, help="The GM's Guide 05-22 draft PDF (kept outside the repo)."
    )
    parser.add_argument("--out", type=Path, default=CACHE_PATH, help="Where to write the cache.")
    args = parser.parse_args()
    if not args.pdf.is_file():
        print(f"no such file: {args.pdf}", file=sys.stderr)
        return 2
    print_report(run(args.pdf, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
