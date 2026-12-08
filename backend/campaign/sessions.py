"""A night of play, and the two lists that make it worth recording.

Sessions are the referent every time-indexed fact needs (`since_session`, `at_session`);
the graph stays current state plus stamps, not versioned. `PLANNED` (DM intention,
DM-only) and `COVERED` (what happened) are two edges so neither overwrites the other.
`:Session` is apparatus (no `plane`) but carries `campaign` for `delete_campaign`.
"""

from __future__ import annotations

PLANNED = "planned"
PLAYED = "played"

#: `hb:<campaign>:session-<n>`: carries the campaign so `ORPHANED_NODES` can see it.
def session_id(slug: str, number: int) -> str:
    return f"hb:{slug}:session-{number}"


NEXT_NUMBER = """
MATCH (:Campaign {slug:$slug})-[:HAS_SESSION]->(s:Session)
RETURN coalesce(max(s.number), 0) + 1 AS number
"""

OPEN = """
MATCH (c:Campaign {slug:$slug})
MERGE (s:Session {id:$id})
ON CREATE SET s.number = $number, s.campaign = $slug, s.status = $status,
              s.title = $title, s.held_on = $held_on
MERGE (c)-[:HAS_SESSION]->(s)
RETURN s.id AS id, s.number AS number, s.status AS status
"""

LIST = """
MATCH (:Campaign {slug:$slug})-[:HAS_SESSION]->(s:Session)
OPTIONAL MATCH (s)-[:PLANNED]->(p:Section)
OPTIONAL MATCH (s)-[:COVERED]->(c:Section)
RETURN s.id AS id, s.number AS number, s.title AS title,
       s.status AS status, s.held_on AS held_on,
       count(DISTINCT p) AS planned, count(DISTINCT c) AS covered,
       s.closed_at IS NULL AS open
ORDER BY s.number DESC
"""

#: Idempotent: `closed_at IS NULL` makes a second tap a no-op returning 0.
CLOSE = """
MATCH (s:Session {id:$id, campaign:$slug})
WHERE s.closed_at IS NULL
SET s.closed_at = datetime()
RETURN count(s) AS n
"""

PLAN = """
MATCH (s:Session {id:$id, campaign:$slug}), (sec:Section {id:$section})
MERGE (s)-[r:PLANNED]->(sec)
SET r.campaign = $slug, r.rank = $rank
RETURN count(r) AS n
"""

UNPLAN = """
MATCH (:Session {id:$id, campaign:$slug})-[r:PLANNED]->(:Section {id:$section})
DELETE r RETURN count(r) AS n
"""

COVER = """
MATCH (s:Session {id:$id, campaign:$slug}), (sec:Section {id:$section})
MERGE (s)-[r:COVERED]->(sec)
SET r.campaign = $slug
RETURN count(r) AS n
"""

#: What was meant against what was reached: a set difference on read, never stored.
DIFF = """
MATCH (s:Session {id:$id, campaign:$slug})
OPTIONAL MATCH (s)-[:PLANNED]->(p:Section)
WITH s, collect(DISTINCT {id: p.id, heading: p.heading}) AS planned
OPTIONAL MATCH (s)-[:COVERED]->(c:Section)
RETURN planned,
       collect(DISTINCT {id: c.id, heading: c.heading}) AS covered
"""


def open_session(tx, *, slug: str, title: str = "", held_on: str = "",
                 number: int | None = None) -> dict:
    """Start the next session, or re-open one by number.

    Numbered from what exists, so two clients cannot both open "the fifth".
    """
    if number is None:
        number = tx.run(NEXT_NUMBER, {"slug": slug}).single()["number"]
    row = tx.run(OPEN, {
        "slug": slug, "id": session_id(slug, number), "number": number,
        "status": PLANNED, "title": title, "held_on": held_on,
    }).single()
    if row is None:
        raise ValueError(f"no campaign {slug!r} to hold a session")
    return dict(row)


CURRENT = """
MATCH (:Campaign {slug:$slug})-[:HAS_SESSION]->(s:Session)
RETURN s.id AS id ORDER BY s.number DESC LIMIT 1
"""


def current(tx, *, slug: str) -> str:
    """The session a table is in, or `""`: the highest number, not an "open" flag."""
    row = tx.run(CURRENT, {"slug": slug}).single()
    return str(row["id"]) if row else ""


def sessions(tx, *, slug: str) -> list[dict]:
    """Every session, newest first, with how much was meant and reached."""
    return [dict(r) for r in tx.run(LIST, {"slug": slug})]


def close_session(tx, *, slug: str, session: str) -> int:
    """The DM says the night is over: asserted, never inferred from timestamps."""
    row = tx.run(CLOSE, {"slug": slug, "id": session}).single()
    return int(row["n"]) if row else 0


def plan(tx, *, slug: str, session: str, section: str, rank: int = 0) -> int:
    """Mean to run this scene tonight."""
    return tx.run(PLAN, {"slug": slug, "id": session,
                         "section": section, "rank": rank}).single()["n"]


def unplan(tx, *, slug: str, session: str, section: str) -> int:
    return tx.run(UNPLAN, {"slug": slug, "id": session,
                           "section": section}).single()["n"]


def cover(tx, *, slug: str, session: str, section: str) -> int:
    """Record that the table actually reached this scene."""
    return tx.run(COVER, {"slug": slug, "id": session,
                          "section": section}).single()["n"]


def diff(tx, *, slug: str, session: str) -> dict:
    """`{planned, covered, missed, unplanned}` -- computed, never stored."""
    row = tx.run(DIFF, {"slug": slug, "id": session}).single()
    if row is None:
        return {"planned": [], "covered": [], "missed": [], "unplanned": []}
    planned = [p for p in (row["planned"] or []) if p.get("id")]
    covered = [c for c in (row["covered"] or []) if c.get("id")]
    covered_ids = {c["id"] for c in covered}
    planned_ids = {p["id"] for p in planned}
    return {
        "planned": planned,
        "covered": covered,
        # What we didn't get to, and where the table diverged from the plan.
        "missed": [p for p in planned if p["id"] not in covered_ids],
        "unplanned": [c for c in covered if c["id"] not in planned_ids],
    }
