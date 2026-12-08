"""Checks run over every DM reply: what it cites, what it quotes, what it rolled.

Each finding is logged and returned on the turn; nothing here hides or rewrites a
reply. Only what this turn's tool calls returned counts as evidence.

- Citation: every `[book:section]` id in the reply was returned this turn, by
  `lookup_rule` or as a canon passage shown with the question.
- Quote: words in double quotes followed directly by a citation are a verbatim
  slice of that section (emphasis markers and spacing aside, as `canon/passage.py`
  renders them). Quotes with no citation after them are narration (NPC speech).
- Roll: a dice result written in the reply (`1d20+5 = 17`, "rolled a 17") matches
  a `roll` call made this turn, or a number the player gave for their own roll.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass

from backend.agents.roll_tool import rolls_made
from backend.agents.rules_tool import sections_returned
from backend.model.text import ToolCall

logger = logging.getLogger(__name__)

CITATION = "citation"
QUOTE = "quote"
ROLL = "roll"


@dataclass(frozen=True)
class Finding:
    check: str
    detail: str

    def as_dict(self) -> dict:
        return asdict(self)


#: `[srd52:spells/fireball]`, or several ids in one bracket split by `;` or `,`.
#: Adventure passage numbers (`[1]`) have no colon and are not section ids.
_BRACKET = re.compile(r"\[([a-z0-9][a-z0-9-]*:[^\]\s][^\]]*)\]")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]*:\S+$")
#: A quotation directly followed by a bracketed citation.
_CITED_QUOTE = re.compile(
    r"[\"“]([^\"“”]{1,800})[\"”]\s*[,.;:]?\s*\[([^\]]+)\]"
)
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…)\s*")
#: What `canon/passage.py` strips when it renders a passage.
_MARKERS = re.compile(r"[_*­]+")
_SPACE = re.compile(r"\s+")


def _ids_in(bracket: str) -> list[str]:
    return [part.strip() for part in re.split(r"[;,]", bracket) if _ID.match(part.strip())]


def _plain(text: str) -> str:
    return _SPACE.sub(" ", _MARKERS.sub("", text)).strip()


def _is_slice(quote: str, text: str) -> bool:
    """Every piece of the quote (split at an ellipsis) is in the text, in order."""
    plain = _plain(text)
    at = 0
    for piece in (p for p in _ELLIPSIS.split(_plain(quote)) if p):
        found = plain.find(piece.strip(" .,;:"), at)
        if found < 0:
            return False
        at = found + len(piece.strip(" .,;:"))
    return True


def check_citations(
    reply: str, sections: Mapping[str, str], also_shown: Collection[str] = ()
) -> list[Finding]:
    """`sections` is `{id: text}` the rules lookup returned this turn."""
    findings = []
    known = set(sections) | set(also_shown)
    for match in _BRACKET.finditer(reply):
        for section_id in _ids_in(match.group(1)):
            if section_id not in known:
                findings.append(Finding(
                    CITATION, f"cites {section_id}, which no lookup returned this turn"
                ))
    for match in _CITED_QUOTE.finditer(reply):
        quote, ids = match.group(1), _ids_in(match.group(2))
        texts = [sections[i] for i in ids if i in sections]
        if texts and not any(_is_slice(quote, text) for text in texts):
            findings.append(Finding(
                QUOTE, f"quotes {quote[:80]!r}, not the words of {', '.join(ids)}"
            ))
    return findings


#: `1d20+5 = 17`, `[2d6 + 3 → 9]`, `1d20: 14`.
_DICE_RESULT = re.compile(
    r"(\d*d\d+(?:\s*k[hl]\d+)?(?:\s*[+\-−]\s*\d+(?:d\d+)?)*)"
    r"\s*(?:=|→|->|:)\s*\**\s*(\d+)",
    re.IGNORECASE,
)
#: "rolled a 17", "rolls 9", "roll of 4", "roll a natural 20". Not "roll of 15 or
#: higher" (a target) and not "roll 2d6" (asking for dice).
_ROLLED_NUMBER = re.compile(
    r"\broll(?:s|ed)?\s+(?:(?:a|an|of)\s+)?(?:natural\s+|nat\s+)?\**(\d+)\b"
    r"(?!\s*d\d)(?!\s*(?:\+|or\s+(?:higher|more|better|above|less|lower|under)))",
    re.IGNORECASE,
)


def _norm(expression: str) -> str:
    return re.sub(r"\s+", "", expression.lower().replace("−", "-"))


def check_rolls(
    reply: str, rolls: Sequence[Mapping], player_said: str = ""
) -> list[Finding]:
    findings = []
    made = {(_norm(str(r.get("expression", ""))), int(r["total"])) for r in rolls}
    numbers = {int(r["total"]) for r in rolls}
    for r in rolls:
        numbers.update(int(v) for v in r.get("kept", ()))
    player_numbers = {int(n) for n in re.findall(r"\b\d+\b", player_said)}

    for match in _DICE_RESULT.finditer(reply):
        expression, total = _norm(match.group(1)), int(match.group(2))
        if (expression, total) not in made:
            findings.append(Finding(
                ROLL, f"writes {match.group(0).strip()!r}, which no roll call made this turn"
            ))
    for match in _ROLLED_NUMBER.finditer(reply):
        value = int(match.group(1))
        if value not in numbers and value not in player_numbers:
            findings.append(Finding(
                ROLL, f"says {match.group(0).strip()!r}, which no roll call made this turn"
            ))
    return findings


def run(
    reply: str,
    calls: Sequence[ToolCall],
    *,
    player_said: str = "",
    shown: Collection[str] = (),
) -> list[Finding]:
    """Both checks over one reply and the tool calls of its turn; findings are logged."""
    findings = [
        *check_citations(reply, sections_returned(calls), also_shown=shown),
        *check_rolls(reply, rolls_made(calls), player_said=player_said),
    ]
    for finding in findings:
        logger.warning("DM reply failed the %s check: %s", finding.check, finding.detail)
    return findings
