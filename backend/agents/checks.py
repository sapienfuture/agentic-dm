"""Checks run over every DM reply: what it cites, what it quotes, what it rolled.

Each finding is logged and returned on the turn; nothing here hides or rewrites a
reply. Only what this turn's tool calls returned counts as evidence.

- Citation: every `[book:section]` id in the reply was returned this turn, by
  `lookup_rule` or as a canon passage shown with the question.
- Quote: words in double quotes followed directly by a citation are a verbatim
  slice of that section (emphasis markers and spacing aside, as `canon/passage.py`
  renders them). Quotes with no citation after them are narration (NPC speech).
- Roll: a dice result written in the reply (`1d20+5 = 17`, "rolled a 17", "Attack
  roll: 17") matches a `roll` call made this turn, or a number the player gave for
  their own roll. Best-effort: it reads the forms the prompt asks for and the common
  prose ones, so a roll written some other way can slip past it.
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
_BRACKET = re.compile(r"\[([A-Za-z0-9][\w-]*:[^\]\s][^\]]*)\]")
#: Something after the colon must be a letter, so `[HP:12]` is not a citation.
_ID = re.compile(r"^[A-Za-z0-9][\w-]*:(?=\S*[A-Za-z])\S+$")
#: A quotation directly followed by a bracketed citation.
_CITED_QUOTE = re.compile(
    r"[\"“]([^\"“”]{1,800})[\"”]\s*[,.;:]?\s*\[([^\]]+)\]"
)
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|…)\s*")
#: What `canon/passage.py` strips when it renders a passage.
_MARKERS = re.compile(r"[_*­]+")
_SPACE = re.compile(r"\s+")
#: Typography a model types differently from a PDF: curly quotes, dashes.
_FOLD = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2212": "-",
})


def _ids_in(bracket: str) -> list[str]:
    return [part.strip() for part in re.split(r"[;,]", bracket) if _ID.match(part.strip())]


def _plain(text: str) -> str:
    return _SPACE.sub(" ", _MARKERS.sub("", text).translate(_FOLD)).strip()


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


def _plain_map(text: str) -> tuple[str, list[int]]:
    """`_plain(text)`, with the index in `text` each of its characters came from."""
    out: list[str] = []
    origin: list[int] = []
    for i, ch in enumerate(text):
        if _MARKERS.fullmatch(ch):
            continue
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                origin.append(i)
            continue
        out.append(ch.translate(_FOLD))
        origin.append(i)
    while out and out[-1] == " ":
        out.pop()
        origin.pop()
    return "".join(out), origin


def _slice_of(quote: str, text: str) -> str | None:
    """The section's own words for a quote, pieces joined by ' … ', or None if not a slice.

    Found in `_plain` space, as `_is_slice` does, then cut from `text` itself and
    rendered as `canon/passage.py` renders: emphasis markers and soft hyphens out,
    nothing added or rewritten.
    """
    plain, origin = _plain_map(text)
    at = 0
    pieces = []
    for raw in (p for p in _ELLIPSIS.split(_plain(quote)) if p):
        found = -1
        for piece in (raw.strip(), raw.strip(" .,;:")):
            if piece and (found := plain.find(piece, at)) >= 0:
                break
        if found < 0:
            return None
        end = found + len(piece)
        pieces.append(_MARKERS.sub("", text[origin[found]:origin[end - 1] + 1]).strip())
        at = end
    return " … ".join(pieces) if pieces else None


#: A scrap like "0" or "the" is in nearly every section; a book block needs words.
MIN_QUOTE_WORDS = 2
_WORDS = re.compile(r"[^\W\d_]{2,}")


def verified_quotes(reply: str, sections: Mapping[str, str]) -> list[dict]:
    """Each cited quote that is a slice of a section this turn's lookup RETURNED.

    `sections` is `{id: text}` from `sections_returned`, never the canon shown with
    the question: with no text there is nothing to check the words against. Returns
    `{cite, quote, slice}`: the one id whose text holds it, the model's words as
    written (to find them in the reply) and the book's own words (what a screen may
    show as the book).
    """
    out = []
    for match in _CITED_QUOTE.finditer(reply):
        quote, ids = match.group(1).strip(), _ids_in(match.group(2))
        if len(_WORDS.findall(quote)) < MIN_QUOTE_WORDS:
            continue
        for section_id in ids:
            if section_id in sections and (cut := _slice_of(quote, sections[section_id])):
                # Only the section that holds the words: naming a second id from
                # the same bracket would attribute the book's words to it too.
                out.append({"cite": [section_id], "quote": quote, "slice": cut})
                break
    return out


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
_NOT_A_RESULT = (
    r"(?!\s*d\d)(?!\s*(?:\+|or\s+(?:higher|more|better|above|less|lower|under)))"
)
#: "rolled a 17", "roll of 4", "roll a natural 20", "Attack roll: 17". Not "roll of
#: 15 or higher" (a target) and not "roll 2d6" (asking for dice).
_ROLLED_NUMBER = re.compile(
    r"\b(?:rolled|rolls?\s+(?:a|an|of)|roll\s*:|result\s*:)\s*(?:a\s+|an\s+)?"
    r"(?:natural\s+|nat\s+)?\**(\d+)\b" + _NOT_A_RESULT,
    re.IGNORECASE,
)
#: Bare "rolls 9": a result only where the clause ends, not "roll 2 saving throws".
_BARE_ROLL = re.compile(
    r"\brolls?\s+\**(\d+)\b" + _NOT_A_RESULT
    + r"(?=\**\s*(?:[.,;!)\]]|$|\s+(?:and|but|on|for|to|vs|against)\b))",
    re.IGNORECASE,
)


def _norm(expression: str) -> str:
    flat = re.sub(r"\s+", "", expression.lower().replace("−", "-"))
    return re.sub(r"(?<![\d)])d(?=\d)", "1d", flat)


def check_rolls(
    reply: str, rolls: Sequence[Mapping], player_said: str = ""
) -> list[Finding]:
    findings = []
    made = {(_norm(str(r.get("expression", ""))), int(r["total"])) for r in rolls}
    #: A first term shown on its own ("1d20 = 12, plus 5 = 17") is that die's face.
    faces = {
        (_norm(str(r.get("expression", ""))), int(v)) for r in rolls for v in r.get("kept", ())
    }
    numbers = {int(r["total"]) for r in rolls}
    for r in rolls:
        numbers.update(int(v) for v in r.get("kept", ()))
    player_numbers = {int(n) for n in re.findall(r"\b\d+\b", player_said)}

    for match in _DICE_RESULT.finditer(reply):
        expression, total = _norm(match.group(1)), int(match.group(2))
        part_of = any(full.startswith(expression) and value == total for full, value in faces)
        if (expression, total) not in made and not part_of and total not in player_numbers:
            findings.append(Finding(
                ROLL, f"writes {match.group(0).strip()!r}, which no roll call made this turn"
            ))
    said = [*_ROLLED_NUMBER.finditer(reply), *_BARE_ROLL.finditer(reply)]
    for match in said:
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
