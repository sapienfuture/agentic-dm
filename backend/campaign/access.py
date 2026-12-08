"""Who may do what at a table. The OWNER changes it; the DM CHAIR gets the DM view.

Kept apart on purpose (Seth, 2026-12-08): an owner seated as a player still writes."""

from __future__ import annotations

from backend.campaign import ownership, roles

#: Join edges that assert nothing about the world: neither view counts them.
PLUMBING = [
    "REFERS_TO", "IN_SECTION", "ALIAS_OF", "CO_OCCURS_WITH", "USES_ALIAS",
    "DESCRIBES", "HAS_SECTION", "HAS_CHAPTER", "NEXT", "REVEALED",
]

#: A rulebook is public. Derived in the query: a passed-in `''` prefix would open everything.
PUBLIC = """
  EXISTS {
    MATCH (b:Book) WHERE b.reference = true AND %s STARTS WITH b.slug + ':'
  }
"""

_MAY_READ = """
MATCH (c:Campaign {slug:$slug}), (t) WHERE t.id = $target
RETURN ((c)-[:REVEALED]->(t) OR """ + PUBLIC % "t.id" + """) AS ok
"""


def public_clause(alias: str) -> str:
    """The rulebook test for one bound variable."""
    return PUBLIC % f"{alias}.id"


def is_dm_chair(tx, *, slug: str, reader: str) -> bool:
    """The DM view. Every unknown falls to the player view: a closed door, not a spoiler."""
    if not reader:
        return True
    return roles.role_of(tx, slug=slug, reader=reader) == roles.DM


def may_read(tx, *, slug: str, reader: str, target: str) -> bool:
    """The DM chair reads everything; a player only what was revealed, or a rulebook."""
    if is_dm_chair(tx, slug=slug, reader=reader):
        return True
    row = tx.run(_MAY_READ, {"slug": slug, "target": target}).single()
    return bool(row and row["ok"])


def may_write(tx, *, slug: str, reader: str) -> bool:
    """The owner, anyone on an unowned table, or anyone when nobody is identified."""
    return ownership.may_write(ownership.owner_of(tx, slug), reader)


def may_claim(tx, *, slug: str, reader: str) -> bool:
    """An identified reader's first write on an unowned table makes it theirs."""
    return bool(reader) and not ownership.owner_of(tx, slug)


def claim(tx, *, slug, reader) -> tuple[bool, str]:
    """Claim an unowned table: (won, owner). Lost when another reader committed first."""
    owner = ownership.claim(tx, slug, reader)
    return ownership.may_write(owner, reader), owner
