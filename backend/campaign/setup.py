"""Making a table, and the few things that are true of the whole of it.

Settings (name, books, game system) are properties on `:Campaign`; the premise is prose, stored as
one campaign `:Section` at `hb:<slug>:the-premise` so the mention scan connects it like
any other writing. Removing a book drops `DRAWS_ON` only, never the DM's prose.
"""

from __future__ import annotations

from backend.campaign.model import CAMPAIGN_PLANE, DRAWS_ON
from backend.system import DEFAULT_SYSTEM


def premise_id(slug: str) -> str:
    return f"hb:{slug}:the-premise"


BOOKS = """
MATCH (b:Book)
OPTIONAL MATCH (b)-[:HAS_CHAPTER]->(ch:Chapter)
RETURN b.slug AS slug, coalesce(b.title, b.slug) AS title,
       count(ch) AS chapters
ORDER BY b.slug
"""

SETTINGS = """
MATCH (c:Campaign {slug:$slug})
OPTIONAL MATCH (c)-[:DRAWS_ON]->(b:Book)
OPTIONAL MATCH (c)-[:HAS_SECTION]->(p:Section {id:$premise})
RETURN c.slug AS slug, c.name AS name, coalesce(c.owner, '') AS owner,
       coalesce(c.system, $default) AS system,
       [x IN collect(b.slug) WHERE x IS NOT NULL] AS books,
       coalesce(p.text, '') AS premise
"""

SYSTEM = """
MATCH (c:Campaign {slug:$slug})
RETURN coalesce(c.system, $default) AS system
"""


def system_of(session, slug: str) -> str:
    """The campaign's game-system key; the default for a table made before systems."""
    row = session.run(SYSTEM, {"slug": slug, "default": DEFAULT_SYSTEM}).single()
    return dict(row)["system"] if row else DEFAULT_SYSTEM


RENAME = """
MATCH (c:Campaign {slug:$slug})
SET c.name = $name
RETURN c.slug AS slug, c.name AS name
"""

DRAW_ON = f"""
MATCH (c:Campaign {{slug:$slug}}), (b:Book {{slug:$book}})
MERGE (c)-[:{DRAWS_ON}]->(b)
RETURN b.slug AS slug
"""

STOP_DRAWING = f"""
MATCH (:Campaign {{slug:$slug}})-[r:{DRAWS_ON}]->(:Book {{slug:$book}})
DELETE r RETURN count(r) AS n
"""

WRITE_PREMISE = """
MATCH (c:Campaign {slug:$slug})
MERGE (s:Section {id:$id})
ON CREATE SET s.heading = $heading, s.plane = $plane, s.campaign = $slug,
              s.kind = 'premise'
SET s.text = $text, s.edited = true
MERGE (c)-[:HAS_SECTION]->(s)
RETURN s.id AS id
"""


def books(tx) -> list[dict]:
    """Every book the graph holds, for the picker on the setup screen."""
    return [dict(r) for r in tx.run(BOOKS)]


def settings(tx, *, slug: str) -> dict:
    """What is true of the whole table."""
    row = tx.run(SETTINGS, {"slug": slug, "premise": premise_id(slug),
                           "default": DEFAULT_SYSTEM}).single()
    if row is None:
        raise ValueError(f"no table {slug!r}")
    return dict(row)


def rename(tx, *, slug: str, name: str) -> dict:
    """Change what the table is called, never its slug: every campaign node carries
    the slug, so changing it would orphan the table."""
    if not name.strip():
        raise ValueError("a table needs a name")
    row = tx.run(RENAME, {"slug": slug, "name": name.strip()}).single()
    if row is None:
        raise ValueError(f"no table {slug!r}")
    return dict(row)


def draw_on(tx, *, slug: str, book: str) -> str:
    """Add a book this table plays from."""
    row = tx.run(DRAW_ON, {"slug": slug, "book": book}).single()
    if row is None:
        raise ValueError(f"no table {slug!r} or no book {book!r}")
    return str(row["slug"])


def stop_drawing(tx, *, slug: str, book: str) -> int:
    """Stop playing from a book. Removes the edge, not prose the DM wrote about it."""
    return tx.run(STOP_DRAWING, {"slug": slug, "book": book}).single()["n"]


def write_premise(tx, *, slug: str, text: str) -> dict:
    """Say what this campaign is, as a section the mention scan reads like any other."""
    row = tx.run(WRITE_PREMISE, {
        "slug": slug, "id": premise_id(slug), "text": text,
        "heading": "What this campaign is", "plane": CAMPAIGN_PLANE,
    }).single()
    if row is None:
        raise ValueError(f"no table {slug!r}")
    return dict(row)
