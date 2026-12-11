"""Who sits at a table, and in which chair.

`ownership.py` answers "is this your table"; this answers "whose chair is this".
No co-DM: the one DM is the owner, and `ROLES` admits only `PLAYER`, so `seat()`
cannot grant `dm`. A seat is a `PLAYS_IN` edge (one person can run one table and play
at another); `:Player` is apparatus, not the PC. Default deny: no seat, no role,
except the owner, who is DM without being seated.
"""

from __future__ import annotations

DM = "dm"
PLAYER = "player"
ROLES = frozenset({PLAYER})

SEAT = """
MATCH (c:Campaign {slug:$slug})
MERGE (p:Player {reader:$reader, campaign:$slug})
MERGE (p)-[r:PLAYS_IN]->(c)
SET r.role = $role, p.campaign = $slug
RETURN r.role AS role
"""

ROLE_OF = """
MATCH (c:Campaign {slug:$slug})
OPTIONAL MATCH (p:Player {reader:$reader, campaign:$slug})-[r:PLAYS_IN]->(c)
RETURN coalesce(r.role, '') AS role, coalesce(c.owner, '') AS owner
"""

SEATED = """
MATCH (p:Player {campaign:$slug})-[r:PLAYS_IN]->(:Campaign {slug:$slug})
RETURN p.reader AS reader, r.role AS role ORDER BY p.reader
"""

UNSEAT = """
MATCH (p:Player {reader:$reader, campaign:$slug})
DETACH DELETE p RETURN count(p) AS n
"""


def seat_local_player(tx, *, slug: str) -> None:
    # It owns characters but is not a removable invitation in Setup.
    tx.run("MATCH (:Campaign {slug:$slug}) "
           "MERGE (:Player {reader:'', campaign:$slug})", {"slug": slug}).consume()


def seat(tx, *, slug: str, reader: str, role: str) -> str:
    """Give this reader a chair at this table.

    MERGEd on `(reader, campaign)` so reseating moves the chair; MATCHes the campaign
    so a slug typo cannot conjure a table.
    """
    if role not in ROLES:
        raise ValueError(f"{role!r} is not a chair at this table: {sorted(ROLES)}")
    if not reader:
        raise ValueError("a seat needs somebody to sit in it")
    row = tx.run(SEAT, {"slug": slug, "reader": reader, "role": role}).single()
    return (row["role"] if row else "") or ""


def role_of(tx, *, slug: str, reader: str) -> str:
    """This reader's chair, or `""`. `DM` only for the owner's unseated default.

    Any seat, including a legacy `dm` row, reads as `PLAYER`: a stored value is never
    trusted to say `DM` (fail-closed). Only a reader with no seat falls through to the
    owner check. An empty reader gets no role; callers decide what that means.
    """
    if not reader:
        return ""
    row = tx.run(ROLE_OF, {"slug": slug, "reader": reader}).single()
    if row is None:
        return ""
    if row["role"]:
        return PLAYER
    return DM if row["owner"] and row["owner"] == reader else ""


RUNS_A_TABLE = """
RETURN $reader <> '' AND EXISTS {
  MATCH (c:Campaign) WHERE c.owner = $reader
} AS runs
"""


TABLES_FOR = """
MATCH (c:Campaign)
WHERE $reader <> '' AND (
  c.owner = $reader
  OR EXISTS { MATCH (:Player {reader:$reader})-[:PLAYS_IN]->(c) }
)
RETURN collect(c.slug) AS slugs
"""


def tables_for(tx, *, reader: str) -> frozenset[str]:
    """Every table this reader has a claim on: owns, or holds a seat at.

    The empty-reader guard is in the query too, so it is safe without the caller's
    check. The seat branch walks the `PLAYS_IN` edge and ignores its role: any seat is
    membership; `role_of` decides what a seat is worth.
    """
    if not reader:
        return frozenset()
    row = tx.run(TABLES_FOR, {"reader": reader}).single()
    return frozenset(row["slugs"]) if row else frozenset()


def runs_a_table(tx, *, reader: str) -> bool:
    """Whether this reader runs some table, i.e. owns a campaign; no seat makes this true.

    For campaign-less surfaces (`homebrew.dm_only`). An empty reader runs nothing, in
    Python and in the query: unowned tables coalesce `owner` to `''`, so without the
    guard an anonymous caller would "own" every unclaimed table.
    """
    if not reader:
        return False
    row = tx.run(RUNS_A_TABLE, {"reader": reader}).single()
    return bool(row and row["runs"])


def seated(tx, *, slug: str) -> list[dict]:
    """Everyone with a chair, for the settings screen."""
    return [dict(r) for r in tx.run(SEATED, {"slug": slug})]


def unseat(tx, *, slug: str, reader: str) -> int:
    """Take the chair away. Returns how many were removed."""
    return tx.run(UNSEAT, {"slug": slug, "reader": reader}).single()["n"]
