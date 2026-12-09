"""`lookup_rule`: the DM's one way to a rule, read from the campaign's own system books.

A campaign names its game system (`backend.system`); the lookup searches only that
system's rule documents, each by its id prefix, so a 13th Age table never gets a 5e
answer. Each passage comes back with its section id, book, edition and the book's
own words (a verbatim slice, `canon/passage.py`). Nothing found is said plainly:
the DM then tells the player the rule isn't in their books.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from itertools import zip_longest
from typing import Protocol

from backend.canon.retrieval import CanonRetriever, Retrieval
from backend.model.text import Tool, ToolCall
from backend.system import DEFAULT_SYSTEM, get_system

logger = logging.getLogger(__name__)

NAME = "lookup_rule"

#: Passages kept from each book, before interleaving.
PER_BOOK = 3

#: Most searches one lookup runs; the DM writes them, each a few words long.
MAX_SEARCHES = 3

NOT_FOUND = (
    "No passage in this campaign's rule books covers that. Tell the player that rule "
    "isn't in your books and let them make the ruling. Do not state a rule from memory."
)

#: An outage is not an absence: the DM must not say a rule is missing unread.
UNREADABLE = (
    "The rule books could not be read just now. Tell the player so and let them make "
    "the ruling for now. Do not say the rule is missing from their books, and do not "
    "state a rule from memory."
)


class RuleBook(Protocol):
    def retrieve(self, question: str) -> Retrieval: ...


def clean_searches(arguments: dict) -> list[str]:
    """The searches a call asked for: `searches`, else the old `question`; blanks dropped."""
    asked = arguments.get("searches")
    if asked is None:
        asked = [arguments.get("question")]
    elif isinstance(asked, str):
        asked = [asked]
    found = [str(a).strip() for a in asked if a and str(a).strip()]
    return found[:MAX_SEARCHES]


def merge_ranked(lists: Sequence[Sequence], limit: int | None = None) -> list:
    """Rank-interleave passage lists, each search's best first, repeats dropped.

    The one merge: play uses it across a book's searches, and `eval_retrieval
    --searches` calls it too, so the eval scores what play returns.
    """
    seen: set[str] = set()
    merged = []
    for rank in zip_longest(*lists):
        for p in rank:
            if p is None or p.section_id in seen:
                continue
            seen.add(p.section_id)
            merged.append(p)
    return merged if limit is None else merged[:limit]


def searched(
    retriever: RuleBook, searches: Sequence[str], *, limit: int | None = None
) -> Retrieval:
    """Every search through one retriever, merged as `merge_ranked` merges them."""
    results = [retriever.retrieve(s) for s in searches]
    anchors = tuple(dict.fromkeys(a for r in results for a in r.anchors))
    return replace(
        results[0], anchors=anchors,
        passages=tuple(merge_ranked([r.passages for r in results], limit)),
    )


def _book(prefix: str) -> RuleBook:
    return CanonRetriever(book=prefix, limit=PER_BOOK)


def lookup_rule(
    system: str | None,
    *,
    retriever_for: Callable[[str], RuleBook] = _book,
    per_book: int = PER_BOOK,
) -> Tool:
    """The tool for one campaign's system; `system=None` means the default system."""
    rules = get_system(system or DEFAULT_SYSTEM)
    documents = list(rules.RULE_DOCUMENTS.values())

    def handler(arguments: dict) -> str:
        searches = clean_searches(arguments)
        if not searches:
            return json.dumps({"error": "give 1 to 3 searches"})
        per_doc, unreadable = [], []
        for doc in documents:
            try:
                found = searched(retriever_for(doc.prefix), searches)
            except Exception:  # noqa: BLE001 - one unreadable book must not hide the rest
                logger.warning("rules lookup failed in %s", doc.prefix, exc_info=True)
                unreadable.append(doc.prefix)
                continue
            per_doc.append([
                {
                    "section_id": p.section_id,
                    "book": doc.title,
                    "edition": rules.edition_label(doc.edition),
                    "heading": p.section,
                    "text": p.text,
                    **({"truncated": True} if p.truncated else {}),
                }
                for p in found.passages[:per_book]
            ])
        # Rank-interleaved: each book's best first, so no book's order is overruled.
        passages = [p for rank in zip_longest(*per_doc) for p in rank if p]
        out: dict = {"found": bool(passages), "passages": passages}
        if not passages:
            out["message"] = UNREADABLE if unreadable else NOT_FOUND
        if unreadable:
            out["unreadable"] = unreadable
        return json.dumps(out)

    return Tool(
        name=NAME,
        description=(
            f"Look up a rule in this campaign's {rules.NAME} books. Use for EVERY rules "
            "question or ruling, before answering. Search for the rule, not the "
            "situation. Make the first search ONE full sentence (under 12 words) that "
            f"asks for the rule in {rules.NAME}'s own terms, as its rulebook would "
            "state it. Use a second or third search only for another name the rule "
            "might go by. Never borrow another game's rule names. Returns passages "
            "with a section id, book, edition and the book's exact words; cite the id "
            "in square brackets. If it finds nothing, the rule isn't in the player's books."
        ),
        schema={
            "type": "object",
            "properties": {
                "searches": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": MAX_SEARCHES,
                    "description": (
                        f"1 to {MAX_SEARCHES} searches. The first is one full sentence "
                        f"(under 12 words) asking for the rule in {rules.NAME} terms, "
                        "not the situation: the rulebook's words for the rule, not how "
                        "the player described what happened. Any others are short "
                        "alternate names for the same rule."
                    ),
                }
            },
            "required": ["searches"],
        },
        handler=handler,
    )


def sections_returned(calls: Sequence[ToolCall]) -> dict[str, str]:
    """`{section id: text}` every `lookup_rule` call of a turn returned."""
    found: dict[str, str] = {}
    for call in calls:
        if call.name != NAME:
            continue
        try:
            payload = json.loads(call.result)
        except (TypeError, ValueError):
            continue
        for passage in payload.get("passages", ()):
            found[passage["section_id"]] = passage.get("text", "")
    return found
