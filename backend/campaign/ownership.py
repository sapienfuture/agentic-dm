"""Whose table a campaign is, and who may write to it.

`ReaderGate` authenticates; this authorises, so one token-holder cannot write to
another's table. An owner is a reader's name (no accounts). Unowned is open, not a
hole: the first write by an identified reader claims it.
"""

from __future__ import annotations

OWNER_OF = """
MATCH (c:Campaign {slug:$slug}) RETURN coalesce(c.owner, '') AS owner
"""

# Lock first, then look: a WHERE checked before the lock let a racing claim overwrite.
CLAIM = """
MATCH (c:Campaign {slug:$slug})
SET c._claiming = true
REMOVE c._claiming
WITH c
SET c.owner = CASE WHEN coalesce(c.owner, '') = '' THEN $reader ELSE c.owner END
RETURN c.owner AS owner
"""


def may_write(owner: str, reader: str) -> bool:
    """Whether this reader may change this campaign's material.

    Allowed when the campaign has no owner, when nobody is identified (`ACCESS_TOKENS`
    unset, local dev), or when the reader is the owner. An identified non-owner of an
    owned campaign is refused.
    """
    return not owner or not reader or owner == reader


def owner_of(tx, slug: str) -> str:
    """The campaign's owner, or `""` when it has none or does not exist."""
    row = tx.run(OWNER_OF, {"slug": slug}).single()
    return (row["owner"] if row else "") or ""


def claim(tx, slug: str, reader: str) -> str:
    """Record this reader as the owner if nobody holds it yet; return who owns it now.

    First commit wins; MATCH not MERGE, so a slug typo cannot create a table.
    """
    if not reader:
        return ""
    row = tx.run(CLAIM, {"slug": slug, "reader": reader}).single()
    return (row["owner"] if row else "") or ""
