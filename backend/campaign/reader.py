"""Shaping what a DM is shown, apart from the routes that fetch it.

Pure functions (rows in, response out) so the rules are testable without HTTP
or a graph.
"""

from __future__ import annotations

import json

#: Chars either side of a mention when no sentence end is found.
QUOTE_WINDOW = 220


def sentences_at(text: str, offsets: list[int], limit: int = 3) -> list[str]:
    """The sentences that name the thing, quoted verbatim, never summarised.

    Falls back to a small window when there is no sentence end (headings, table
    rows): a quote that runs on is worse than one that stops early.
    """
    found: list[str] = []
    for offset in offsets[:limit]:
        if not 0 <= offset < len(text):
            continue
        start = text.rfind(".", 0, offset) + 1
        end = text.find(".", offset)
        if end == -1 or end - start > QUOTE_WINDOW * 2:
            start = max(0, offset - QUOTE_WINDOW)
            end = min(len(text), offset + QUOTE_WINDOW)
        quote = " ".join(text[start : end + 1].split()).strip()
        if quote and quote not in found:
            found.append(quote)
    return found


def entity_card(row: dict) -> dict:
    """One entity, as the reader's card wants it.

    Drops `named_in` rows with no `section_id` (an empty `collect`, not a real
    citation). `named_by_book` is only ever stored as false, so absence is true.
    """
    found = dict(row)
    found["invented"] = json.loads(found["invented"]) if found.get("invented") else []
    found["named_in"] = [
        {
            "section_id": where["section_id"],
            "heading": where["heading"],
            "plane": where["plane"],
            "says": sentences_at(where.get("text") or "", where.get("offsets") or []),
        }
        for where in (found.get("named_in") or ())
        if where.get("section_id")
    ]
    found["labels"] = [x for x in (found.get("labels") or []) if x != "Entity"]
    found["named_by_book"] = found.get("named_by_book") is not False
    return found
