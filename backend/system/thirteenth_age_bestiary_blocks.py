"""Turn the lines of one stat block into a `Monster`, and say plainly what it could not read.

The book's shapes this understands: a 16 pt name, an italic "3rd level wrecker [Humanoid]"
line, "Initiative: +6", bold attack lines ("Name +8 vs. AC\u2014" then the damage), indented
trigger lines ("Natural 16+: ..."), "Miss:", "Limited use:", plain specials, a "Nastier
Special" heading, and the stat bar that ends the block. Anything off the pattern becomes a
miss for hand typing; the reader never guesses a number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import pymupdf

from backend.system.thirteenth_age_bestiary_pages import NAME_SIZE, Bar, Line, stream
from backend.system.thirteenth_age_monsters import LOWER_PD_MD, Monster

_SIZES = ("Large", "Huge", "Small", "Tiny")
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
#: "Any hit:" alone; "Any hit so long as ..." has a condition the code can't check.
_ANY_HIT = re.compile(r"^Any hit\s*:\s*(?P<text>.*)$")
_IMMEDIATE = re.compile(r"immediate\s+(easy|normal|hard)\s+save", re.IGNORECASE)
_ONGOING = re.compile(r"(\d+) ongoing [a-z]+ damage", re.IGNORECASE)
_SAVE = re.compile(r"\((easy|normal|hard) save", re.IGNORECASE)
_CONDITIONS = (
    "dazed", "weakened", "stuck", "vulnerable", "hampered", "stunned", "confused",
    "fear", "paralyzed", "blinded", "deafened", "helpless",
)  # fmt: skip
_ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)$")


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
    any_hit = _ANY_HIT.match(text)
    if any_hit:
        rest = _clean(any_hit["text"])
        return {"kind": "any_hit", "text": rest, "effects": _effects(rest)}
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
    immediate_m = _IMMEDIATE.search(text)
    guard = {"immediate": immediate_m.group(1).lower()} if immediate_m else {}
    effects: list[dict[str, Any]] = []
    for m in _ONGOING.finditer(text):
        effects.append({"kind": "ongoing", "amount": int(m.group(1)), "save": save, **guard})
    lowered = text.lower()
    for cond in _CONDITIONS:
        if re.search(rf"\b(?:is|are|be|becomes?|and)\s+(?:\w+\s+and\s+)?{cond}\b", lowered):
            effects.append({"kind": "condition", "condition": cond, "save": save, **guard})
    return effects


def _build_attack(paragraph: list[Line], extra: list[str]) -> dict[str, Any] | None:
    """One attack paragraph and the trigger paragraphs under it, or None if it isn't one."""
    head = _join([ln.text for ln in paragraph])
    m = _ATTACK.match(head)
    if not m:
        return None
    paren = m["paren"].strip()
    defense = LOWER_PD_MD if m["defense"].startswith("the lower") else m["defense"]
    attack: dict[str, Any] = {
        "name": _clean(m["name"]).rstrip(":"),
        "bonus": _int(m["bonus"]),
        "defense": defense,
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


def _level_line(text: str) -> dict[str, Any] | None:
    """Level, strength, role, tags and size from a level line such as "3rd level elite wrecker"."""
    m = _LEVEL.match(text)
    if not m:
        return None
    words = m.group(2).lower()
    tag_words = tuple(w for tag in re.findall(r"\[([^\]]*)\]", m.group(3)) for w in tag.split())
    strength = next(
        (
            value
            for word, value in _STRENGTHS.items()
            if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", words)
        ),
        "normal",
    )
    role = _clean(re.sub(r"\b(?:mook|weakling|elite|double-strength|triple-strength)\b", "", words))
    return {
        "level": int(m.group(1)),
        "strength": strength,
        "role": role or "troop",
        "tags": list(tag_words),
        "size": next((w.lower() for w in tag_words if w in _SIZES), "normal"),
        "mook": strength == "mook",
    }


class _Body:
    """The paragraphs of a stat block, sorted into attacks, triggers, specials and problems."""

    def __init__(self) -> None:
        self.attacks: list[dict[str, Any]] = []
        self.specials: list[str] = []
        self.nastier: list[str] = []
        self.problems: list[str] = []
        self.current: dict[str, Any] | None = None
        self.in_nastier = False

    def add(self, para: list[Line]) -> None:
        text = _join([ln.text for ln in para])
        if re.fullmatch(r"Nastier Specials?:?", text, re.IGNORECASE):
            self.in_nastier, self.current = True, None
        elif self.in_nastier:
            self.nastier.append(text)
        elif not self._attack(para, text) and not self._under_attack(para, text):
            self.current = None
            self.specials.append(text)

    def _attack(self, para: list[Line], text: str) -> bool:
        attack = _build_attack(para, self.specials)
        if attack is not None and "unmodeled" in attack:
            self.problems.append(f"attack needs hand typing: {attack['unmodeled']}")
            self.current = None
        elif attack is not None:
            attack["triggers"] = []
            self.attacks.append(attack)
            self.current = attack
        elif re.search(r"[+\u2212-]\d+\s+vs\.", text) and "\u2014" in text:
            self.problems.append("an attack line did not match the book's pattern")
            self.current = None
        else:
            return False
        return True

    def _under_attack(self, para: list[Line], text: str) -> bool:
        """A trigger, miss, limited-use or rider line under the attack above it."""
        cur = self.current
        if cur is None:
            return False
        trig = _trigger(text)
        if trig is not None:
            cur["triggers"].extend(trig if isinstance(trig, list) else [trig])
        elif para[0].indent > _INDENT:
            self._rider(cur, text)
        else:
            return False
        return True

    def _rider(self, cur: dict[str, Any], text: str) -> None:
        miss = re.match(r"^Miss:\s*(.*)$", text)
        limited = re.match(r"^Limited use:\s*(.*)$", text)
        if miss:
            dm = _DAMAGE.match(_clean(miss.group(1)))
            if dm:
                cur["miss_damage"] = dm["dice"]
            extra = dm["more"] if dm else _clean(miss.group(1))
            if extra:
                self.specials.append(f"{cur['name']} miss: {extra}")
        elif limited:
            rate = re.match(r"\d+/\w+", limited.group(1))
            cur["limited_use"] = rate.group() if rate else limited.group(1).split(".")[0].strip()
        else:
            self.specials.append(f"{cur['name']}: {text}")


def _assemble(draft: Draft, bar: Bar | None) -> Read:
    name = draft.name or f"(unnamed, page {draft.page + 1})"
    head = _level_line(draft.level_line)
    if head is None:
        return Read(None, name, draft.page, ["level line"])
    body = _Body()
    for para in _paragraphs(draft.body):
        body.add(para)
    problems = list(body.problems)
    for missing, label in ((draft.initiative is None, "initiative"), (bar is None, "stat bar")):
        if missing:
            problems.append(label)
    if not body.attacks:
        problems.append("no attacks")
    if not draft.name:
        problems.append("name")
    if problems or bar is None or draft.initiative is None:
        return Read(None, name, draft.page, problems)
    monster = Monster.from_dict(
        {
            "name": draft.name,
            **head,
            "initiative": draft.initiative,
            "ac": bar.ac,
            "pd": bar.pd,
            "md": bar.md,
            "hp": bar.hp,
            "attacks": body.attacks,
            "specials": body.specials,
            "nastier_specials": body.nastier,
        }
    )
    return Read(monster, draft.name, draft.page, [])


def read_monsters(doc: pymupdf.Document, pages: range) -> list[Read]:
    reads: list[Read] = []
    name = ""
    draft: Draft | None = None
    for item in stream(doc, pages):
        if isinstance(item, Bar):
            if draft is not None:
                reads.append(_assemble(draft, item))
                draft = None
            continue
        ln = item
        if draft is None:
            if NAME_SIZE[0] <= ln.size <= NAME_SIZE[1]:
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
        if NAME_SIZE[0] <= ln.size <= NAME_SIZE[1]:
            name = ln.text  # a name inside a block means the block lost its bar
            reads.append(_assemble(draft, None))
            draft = None
            continue
        draft.body.append(ln)
    if draft is not None:
        reads.append(_assemble(draft, None))
    return reads
