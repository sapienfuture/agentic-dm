"""The sentence a mention sits in, derived from section text rather than stored.

INVARIANT: a passage is a verbatim slice of its section's text, `text[low:high]`;
rendering only removes emphasis markers and soft hyphens, never adds or rewrites.
`sentence_bounds` returns the offsets, shared with co-occurrence so both agree on
one span; `derive_passage` renders them. Boundaries err long (cutting a name is
worse than an extra clause), and newlines are hard boundaries.
"""

from __future__ import annotations

import re

#: Cap on a passage: the longest real sentence in the corpus derives to 296.
PASSAGE_MAX = 300

#: What may trail the punctuation and still belong to the sentence it ends.
_CLOSERS = "\"')]}_*”’"

#: A CANDIDATE boundary; `_closes_a_sentence` decides which are real.
_SENTENCE_END = re.compile(rf"[.?!][{re.escape(_CLOSERS)}]*(?=\s|$)")

#: The word before a period. `[^\W_]`, not `\w`: an underscore is emphasis here.
_WORD_BEFORE = re.compile(r"[^\W_]+\Z")

#: A keyed area code (`E5`, `K42`): the period after it is part of the label.
_KEY_CODE = re.compile(r"[a-z]{1,2}\d+[a-z]?\Z", re.IGNORECASE)

#: Abbreviations this corpus actually writes, lowercased. Small on purpose: each
#: entry costs a real boundary. Coins (`cp`, `sp`, `gp`) are left out: they end sentences.
_ABBREVIATIONS = frozenset(
    {"st", "mr", "mrs", "ms", "dr", "mt", "sgt", "lt", "capt", "gen",
     "no", "vs", "etc", "avg", "inc", "fig"}
)

#: Markdown emphasis and U+00AD soft hyphens, stripped ALWAYS at render time so a
#: paragraph renders the same wherever it is cut. Never removed from the section:
#: the offsets index the book's own text.
_MARKERS = re.compile(r"[_*­]+")

_WHITESPACE = re.compile(r"\s")


def _closes_a_sentence(text: str, mark: int) -> bool:
    """Is the punctuation at `mark` a real sentence end?

    A period after a single letter, bare digits, a key code or a known
    abbreviation is not. Errs long: a wrong split cuts a name.
    """
    if text[mark] != ".":
        return True
    word = _WORD_BEFORE.search(text, 0, mark)
    if word is None:
        return True
    token = word.group()
    if len(token) == 1 or token.isdigit() or _KEY_CODE.match(token):
        return False
    return token.lower() not in _ABBREVIATIONS


def _snap_forward(text: str, low: int, limit: int) -> int:
    """The next word start at or after `low`, never past `limit`."""
    space = _WHITESPACE.search(text, low, limit)
    return space.end() if space else low


def _snap_back(text: str, high: int, floor: int) -> int:
    """The last word end at or before `high`, never before `floor`."""
    for index in range(high, floor, -1):
        if text[index - 1].isspace():
            return index - 1
    return high


def sentence_bounds(text: str, offset: int) -> tuple[int, int]:
    """`(low, high)` into `text` for the sentence containing `offset`: THE SHARED RULE.

    Over the cap it falls back to a word-snapped window with about a third of the
    budget behind `offset`, never a truncation that could cut the name itself.
    `low <= offset < high` always holds for an offset inside the text.
    """
    if not text:
        return 0, 0
    offset = max(0, min(offset, len(text) - 1))

    line_start = text.rfind("\n", 0, offset) + 1
    line_end = text.find("\n", offset)
    line_end = len(text) if line_end < 0 else line_end

    start, end = line_start, line_end
    for match in _SENTENCE_END.finditer(text, line_start, line_end):
        if not _closes_a_sentence(text, match.start()):
            continue
        if match.end() <= offset:
            start = match.end()
        else:
            end = match.end()
            break

    while start < offset and text[start].isspace():
        start += 1
    while end > offset + 1 and text[end - 1].isspace():
        end -= 1

    if end - start <= PASSAGE_MAX:
        return start, end

    low = max(start, offset - PASSAGE_MAX // 3)
    high = min(end, low + PASSAGE_MAX)
    low = max(start, min(low, high - PASSAGE_MAX))
    if low > start:
        low = min(_snap_forward(text, low, offset), offset)
    if high < end:
        high = max(_snap_back(text, high, offset + 1), offset + 1)
    return low, high


def derive_passage(text: str, offset: int) -> str:
    """The verbatim span for a mention at `offset`, markers removed. Never None.

    Empty only for empty text; a blank passage otherwise means offset and section came apart.
    """
    low, high = sentence_bounds(text, _past_heading(text, offset))
    return _MARKERS.sub("", text[low:high]).strip()


#: A markdown heading line: `#` through `######`, to the end of the line.
_HEADING_LINE = re.compile(r"^#{1,6} .*$", re.MULTILINE)


def _past_heading(text: str, offset: int) -> int:
    """`offset`, moved to the section's body if it landed in the heading.

    A keyed section names its own place in its title, and a heading-only passage
    tells a DM nothing; the body is on topic by construction.
    """
    heading = _HEADING_LINE.match(text)
    if heading is None or offset >= heading.end():
        return offset
    body = heading.end()
    while body < len(text) and text[body].isspace():
        body += 1
    return body if body < len(text) else offset


def derive_section(text: str, max_chars: int) -> tuple[str, bool]:
    """The whole section, markers removed, and whether it had to be cut.

    Many answers sit far from the mention, beyond any sentence window. Cuts from
    the end, so the opening survives, and truncation is reported, never silent.
    """
    cleaned = _MARKERS.sub("", text).strip()
    if len(cleaned) <= max_chars:
        return cleaned, False
    return cleaned[:max_chars].rstrip(), True
