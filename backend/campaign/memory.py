"""What a conversation remembers (its subgraph), kept across restarts.

A `:SessionMemory` node has no `plane`: it is tooling state, not a claim, and
plane-scoped reads must not have to exclude it. It carries `campaign` so
`delete_campaign` takes it along. Written whole as one JSON string: half a
restored subgraph is worse than none.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

SAVE = """
MERGE (m:SessionMemory {id:$id})
SET m.campaign = $campaign, m.book = $book, m.snapshot = $snapshot,
    m.updated_at = $updated_at
RETURN m.id AS id
"""

LOAD = """
MATCH (m:SessionMemory {id:$id})
RETURN m.snapshot AS snapshot, m.book AS book, m.campaign AS campaign
"""

FORGET = """
MATCH (m:SessionMemory {id:$id}) DETACH DELETE m RETURN count(m) AS n
"""


def save(tx, *, session_id: str, book: str, campaign: str | None,
         snapshot: dict, updated_at: str) -> None:
    """Write this session's memory. One node, one string, one write."""
    tx.run(SAVE, {
        "id": session_id, "campaign": campaign, "book": book,
        "snapshot": json.dumps(snapshot), "updated_at": updated_at,
    })


def load(tx, *, session_id: str, book: str, campaign: str | None) -> dict | None:
    """This session's memory, or `None`.

    Refuses a memory from another book or campaign: carrying one table's cast
    into another is the cross-plane bleed the scoping exists to stop.
    """
    row = tx.run(LOAD, {"id": session_id}).single()
    if row is None or not row["snapshot"]:
        return None
    if row["book"] != book or row["campaign"] != campaign:
        return None
    try:
        return json.loads(row["snapshot"])
    except (TypeError, ValueError):
        # Log the bug, but don't fail a DM's question over it.
        logger.exception("could not read session memory for %s", session_id)
        return None


def forget(tx, *, session_id: str) -> int:
    """Drop it. `/lab/reset` means the conversation, not just this process's."""
    return tx.run(FORGET, {"id": session_id}).single()["n"]
