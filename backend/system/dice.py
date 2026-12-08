"""The one dice roller. Every roll in the product goes through `roll`.

Notation: `NdM` dice, optionally `khN` / `klN` to keep the highest / lowest N, joined
with `+` / `-` to more dice or plain numbers: `1d20+5`, `4d6kh3`, `2d20kl1+4`,
`1d20+1d4+3`. Anything else raises `ValueError`; a silent zero total would hide a bad
roll at the table.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

#: A guard against a typo rolling a million dice, not a rules limit.
MAX_DICE = 1000

_TERM = re.compile(r"(?:(?P<count>\d+)d(?P<sides>\d+)(?:(?P<keep>k[hl])(?P<n>\d+))?|(?P<flat>\d+))")


@dataclass(frozen=True)
class Die:
    """One rolled die. `kept` is False for a die a keep-highest/lowest dropped."""

    sides: int
    value: int
    kept: bool = True


@dataclass(frozen=True)
class Roll:
    """A finished roll: every die in the order rolled, the flat modifier, the total."""

    expression: str
    dice: tuple[Die, ...]
    modifier: int
    total: int

    @property
    def critical(self) -> bool:
        """A lone d20 that shows 1 or 20."""
        return len(self.dice) == 1 and self.dice[0].sides == 20 and self.dice[0].value in (1, 20)

    def describe(self) -> str:
        """`2d6+3: [4, 5] + 3 = 12`; a dropped die is struck out as `~2~`."""
        shown = ", ".join(str(d.value) if d.kept else f"~{d.value}~" for d in self.dice)
        text = f"{self.expression}: [{shown}]" if self.dice else f"{self.expression}:"
        if self.modifier:
            sign = "+" if self.modifier > 0 else "-"
            text += f" {sign} {abs(self.modifier)}"
        return f"{text} = {self.total}"


def roll(expression: str, *, rng: random.Random | None = None) -> Roll:
    """Roll `expression`. Pass a seeded `rng` in tests."""
    source = rng or random
    text = "".join(expression.lower().split())
    bad = ValueError(f"cannot roll {expression!r}: use notation like 2d6+3, 4d6kh3 or 2d20kl1")
    if not text:
        raise bad
    position = 0
    sign = 1
    dice: list[Die] = []
    modifier = 0
    total = 0
    while True:
        term = _TERM.match(text, position)
        if term is None:
            raise bad
        position = term.end()
        if term["flat"] is not None:
            modifier += sign * int(term["flat"])
            total += sign * int(term["flat"])
        else:
            rolled = _roll_term(term, sign, source, bad)
            dice.extend(rolled)
            total += sign * sum(d.value for d in rolled if d.kept)
        if position == len(text):
            break
        if text[position] not in "+-":
            raise bad
        sign = 1 if text[position] == "+" else -1
        position += 1
    return Roll(expression=expression.strip(), dice=tuple(dice), modifier=modifier, total=total)


def _roll_term(term: re.Match[str], sign: int, source, bad: ValueError) -> list[Die]:
    count, sides = int(term["count"]), int(term["sides"])
    if not 1 <= count <= MAX_DICE or sides < 1:
        raise bad
    values = [source.randint(1, sides) for _ in range(count)]
    kept = [True] * count
    if term["keep"]:
        keep = int(term["n"])
        if keep < 1:
            raise bad
        order = sorted(range(count), key=lambda i: values[i], reverse=term["keep"] == "kh")
        kept = [False] * count
        for i in order[:keep]:
            kept[i] = True
    return [Die(sides=sides, value=v, kept=k) for v, k in zip(values, kept, strict=True)]
