"""The chapter's Baseline Stats tables, and where a monster strays from them."""

from __future__ import annotations

import re
from typing import Any

import pymupdf

from backend.system.thirteenth_age_monsters import Monster

#: How far a printed stat may sit from the Baseline Stats table and still count as "within".
#: The book says it tinkers with the baselines in every design, so this is a band, not equality.
DEFENSE_BAND = 3  # AC, PD, MD, in points
ATTACK_BAND = 3  # attack bonus, in points
HP_BAND = 0.5  # HP, as a fraction of the baseline
_ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)$")


def _int(text: str) -> int:
    return int(text.replace("\u2212", "-"))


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
