"""Turn a DM's question into search terms, by stripping what every question says.

`lucene_query` serves the text fallback, where terms decide WHICH sections come
back; `terms_present` only orders sections the graph anchors already chose, so
it can never add or remove one. Besides grammar, the table's own scaffolding
(`characters`, `party`) is stripped. The lists are short, explicit and English.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Interrogatives and the grammar that carries them. Removed as WORDS.
_QUESTION_WORDS = frozenset(
    """
    who what when where why which how whose whom
    is are was were be been being am
    do does did doing done
    can could shall should will would may might must
    a an the this that these those there here
    i me my we us our you your it its they them their
    of in on at to for from by with about into onto over under
    and or but if then than as so
    """.split()
)

#: The table's own furniture: said about every scene, so it names none.
_TABLE_WORDS = frozenset(
    """
    character characters pc pcs party player players adventurer adventurers
    dm gm campaign session game adventure
    """.split()
)

#: A word this short is noise in a Lucene query; the rule is on letters so `d20` survives.
_MIN_LENGTH = 3

_WORD = re.compile(r"[\w’']+")


def content_terms(question: str) -> list[str]:
    """The words in a question that say what it is ABOUT, in order, deduplicated."""
    seen: dict[str, None] = {}
    for match in _WORD.finditer(question.lower()):
        word = match.group(0).strip("'’")
        if not word or word in _QUESTION_WORDS or word in _TABLE_WORDS:
            continue
        if len(word) < _MIN_LENGTH and not any(ch.isdigit() for ch in word):
            continue
        seen.setdefault(word, None)
    return list(seen)


def terms_present(text: str, terms: Iterable[str]) -> int:
    """How many of `terms` appear in `text` as whole words. Case-folded always.

    Not `spine.mention_pattern`, where case is evidence for a name: these are
    ordinary words, and this only orders passages, never attributes them.
    """
    folded = text.lower()
    return sum(
        1
        for term in terms
        if re.search(rf"(?<![^\W_]){re.escape(term)}(?![^\W_])", folded)
    )


def lucene_query(terms: list[str]) -> str:
    """A Lucene OR query over the terms, each one escaped.

    Escaped so `E5f.` or `~` is never parsed as Lucene syntax. OR, not AND: a
    descriptive question rarely uses the book's vocabulary for every part.
    """
    return " OR ".join(_escape(term) for term in terms if term)


#: Lucene's reserved characters; `\\` first so its escaping is not re-escaped.
_RESERVED = ["\\", "+", "-", "&", "|", "!", "(", ")", "{", "}", "[", "]",
             "^", '"', "~", "*", "?", ":", "/"]


def _escape(term: str) -> str:
    for char in _RESERVED:
        term = term.replace(char, "\\" + char)
    return term


def _fold(word: str) -> str:
    """"runs" and "run" agree; nothing deeper."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _folded_words(text: str) -> set[str]:
    return {_fold(m.group(0).strip("'\u2019")) for m in _WORD.finditer(text.lower())}


def phrase_terms(question: str, table: dict[str, list[str]]) -> list[str]:
    """Rule terms whose phrase has every word in the question, any order. Never an anchor."""
    have = _folded_words(question)
    return [
        term for term, phrases in table.items()
        if any(words and words <= have for words in map(_folded_words, phrases))
    ]
