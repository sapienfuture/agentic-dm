"""Reading and writing a campaign's chain. The only module that runs Cypher for it.

`chain.py` decides what should change (pure); this applies it. Every mutation
re-asserts integrity, against the intended membership, inside the same
transaction, so a bad rewire rolls back. Every applied mutation is logged as a
JSON line: positions live only in pointers, so re-seed plus replay recovers them.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from backend.campaign.chain import Link, Rewire, integrity, walk
from backend.campaign.model import (
    CAMPAIGN_PLANE,
    DRAWS_ON,
    NEXT,
    PART_OF,
    SKIPPED,
    STARTS_AT,
    Campaign,
)
from backend.canon.lookup import CANON_PLANE, write_log_record
from backend.graph.schema import CAMPAIGN_OWNED_LABELS
from backend.system import DEFAULT_SYSTEM

logger = logging.getLogger(__name__)

#: Where chain mutations are recorded, beside `query-log.jsonl`.
DEFAULT_LOG_PATH = Path("data/campaign-log.jsonl")


class ChainCorrupted(Exception):
    """A rewire would have left the running order unsound. Nothing was written."""

    def __init__(self, slug: str, problems: tuple[str, ...]) -> None:
        super().__init__(
            f"refusing to change {slug}'s running order: "
            + "; ".join(problems)
            + " -- nothing was written"
        )
        self.slug = slug
        self.problems = problems


# -- reads ------------------------------------------------------------------

SPINE = """
MATCH (b:Book {slug:$book, plane:$plane})-[:HAS_CHAPTER]->(c:Chapter)-[:HAS_SECTION]->(s:Section)
RETURN s.id AS id
ORDER BY c.index, s.index
"""

CHAIN = f"""
MATCH (a:Section)-[r:{NEXT} {{campaign:$slug}}]->(b:Section)
RETURN a.id AS source, b.id AS target
"""

START = f"""
MATCH (:Campaign {{slug:$slug}})-[:{STARTS_AT}]->(s:Section)
RETURN s.id AS id
"""

SKIPPED_SECTIONS = f"""
MATCH (:Campaign {{slug:$slug}})-[:{SKIPPED}]->(s:Section)
RETURN s.id AS id
"""

CAMPAIGNS = f"""
MATCH (c:Campaign)
OPTIONAL MATCH (c)-[:{DRAWS_ON}]->(b:Book)
RETURN c.slug AS slug, c.name AS name, coalesce(c.system, $default) AS system,
       collect(b.slug) AS books
ORDER BY c.slug
"""


def spine_order(session, book: str) -> list[str]:
    """The book's sections in print order (chapter, section index = pre-order)."""
    return [dict(r)["id"] for r in session.run(SPINE, {"book": book, "plane": CANON_PLANE})]


def read_chain(session, slug: str) -> tuple[frozenset[Link], str | None]:
    links = frozenset(
        (dict(r)["source"], dict(r)["target"]) for r in session.run(CHAIN, {"slug": slug})
    )
    row = session.run(START, {"slug": slug}).single()
    return links, (dict(row)["id"] if row else None)


def read_skipped(session, slug: str) -> frozenset[str]:
    return frozenset(dict(r)["id"] for r in session.run(SKIPPED_SECTIONS, {"slug": slug}))


CANON_ALIASES = """
MATCH (b:Book {slug:$book, plane:$plane})-[:HAS_CHAPTER]->(:Chapter)-[:HAS_SECTION]->(s:Section)
MATCH (s)<-[:IN_SECTION]-(:Mention)-[:REFERS_TO]->(e:Entity {plane:$plane})
MATCH (a:Alias)-[:ALIAS_OF]->(e)
RETURN DISTINCT a.normalized AS normalized, e.id AS id
"""


def canon_aliases(session, books) -> frozenset[tuple[str, str]]:
    """Every canon name the drawn books use, folded, with the entity it names.

    For the cluster planner's collision scan (`hb:` and `<book>:` ids differ, so
    a duplicate name would otherwise mint). Reads the stored `a.normalized`, never
    a second normaliser, so it folds exactly as `BY_ALIAS` matches.
    """
    found: set[tuple[str, str]] = set()
    for book in books:
        for record in session.run(CANON_ALIASES, {"book": book, "plane": CANON_PLANE}):
            row = dict(record)
            if row["normalized"]:
                found.add((row["normalized"], row["id"]))
    return frozenset(found)


def read_campaigns(session) -> list[Campaign]:
    return [
        Campaign(
            slug=dict(r)["slug"],
            name=dict(r)["name"] or dict(r)["slug"],
            books=tuple(b for b in dict(r)["books"] if b),
            system=dict(r)["system"],
        )
        for r in session.run(CAMPAIGNS, {"default": DEFAULT_SYSTEM})
    ]


def set_parent(tx, slug: str, section_id: str, parent_id: str) -> dict:
    """Record what a campaign section sits INSIDE. `""` puts it at top level.

    One parent at a time. Says nothing about order, which is the chain's job.
    """
    tx.run(
        f"MATCH (s:Section {{id:$id}})-[r:{PART_OF}]->() DELETE r", {"id": section_id}
    )
    if not parent_id:
        return {"section_id": section_id, "parent": ""}
    written = tx.run(
        f"""
        MATCH (s:Section {{id:$id, plane:$plane, campaign:$slug}}), (p:Section {{id:$parent}})
        MERGE (s)-[r:{PART_OF}]->(p)
        SET r.campaign = $slug
        RETURN count(r) AS n
        """,
        {"id": section_id, "parent": parent_id, "plane": CAMPAIGN_PLANE, "slug": slug},
    ).single()["n"]
    if not written:
        raise ValueError(f"{section_id} is not this campaign's, or {parent_id} is gone")
    return {"section_id": section_id, "parent": parent_id}


def running_order(session, slug: str) -> list[str]:
    """What this table plays, in order. Derived, never stored twice."""
    links, start = read_chain(session, slug)
    return list(walk(links, start, bound=len(links) + 2).order)


# -- writes -----------------------------------------------------------------


def create(tx, campaign: Campaign, owner: str = "") -> None:
    """The Campaign node and what it draws on. No chain yet.

    `owner` is the reader name (empty on an open deployment), set ON CREATE
    only so re-running cannot transfer ownership. `system` is the same: chosen
    when the table is made, never flipped by a re-run.
    """
    tx.run(
        """
        MERGE (c:Campaign {slug:$slug})
        ON CREATE SET c.owner = $owner, c.system = $system
        SET c.name = $name, c.plane = $plane
        """,
        {"slug": campaign.slug, "name": campaign.name, "system": campaign.system,
         "plane": CAMPAIGN_PLANE, "owner": owner},
    )
    for book in campaign.books:
        tx.run(
            f"""
            MATCH (c:Campaign {{slug:$slug}}), (b:Book {{slug:$book, plane:$plane}})
            MERGE (c)-[:{DRAWS_ON}]->(b)
            """,
            {"slug": campaign.slug, "book": book, "plane": CANON_PLANE},
        )


def delete_campaign(tx, slug: str) -> dict:
    """Remove a campaign and everything it ever wrote. Counted, never silent.

    Canon is never mutated: only campaign-created nodes and edges go, including
    its chain over canon sections. Ordered so nothing is orphaned on the way.
    """
    counts: dict[str, int] = {}

    def run(key: str, cypher: str) -> None:
        counts[key] = tx.run(cypher, {"slug": slug, "plane": CAMPAIGN_PLANE}).single()["n"]

    # Mentions first, or they outlive their sections.
    run("mentions", "MATCH (m:Mention {campaign:$slug}) DETACH DELETE m RETURN count(m) AS n")
    # Every campaign-written relationship, including ones between canon nodes.
    run("relationships", "MATCH ()-[r]->() WHERE r.campaign = $slug DELETE r RETURN count(r) AS n")
    run("sections",
        "MATCH (s:Section {plane:$plane, campaign:$slug}) DETACH DELETE s RETURN count(s) AS n")
    # Before entities: the alias sweep below reaches only names they answered to.
    used = tx.run(
        "MATCH (a:Alias)-[:ALIAS_OF]->(:Entity {plane:$plane, campaign:$slug}) "
        "RETURN collect(DISTINCT a.name) AS names",
        {"slug": slug, "plane": CAMPAIGN_PLANE},
    ).single()["names"]
    run("entities",
        "MATCH (e:Entity {plane:$plane, campaign:$slug}) DETACH DELETE e RETURN count(e) AS n")
    # Every apparatus label, from the one registry a test also checks, so a
    # new label cannot be left behind.
    for label in CAMPAIGN_OWNED_LABELS:
        run(label, f"MATCH (n:{label} {{campaign:$slug}}) DETACH DELETE n "
                   "RETURN count(n) AS n")
    # After entities: one of its aliases goes only when nothing answers to it.
    counts["aliases"] = tx.run(
        "MATCH (a:Alias {plane:$plane}) WHERE a.name IN $names AND NOT (a)-[:ALIAS_OF]->() "
        "DETACH DELETE a RETURN count(a) AS n",
        {"plane": CAMPAIGN_PLANE, "names": used},
    ).single()["n"]
    run("campaign", "MATCH (c:Campaign {slug:$slug}) DETACH DELETE c RETURN count(c) AS n")
    return counts


def apply_rewire(
    tx, slug: str, rewire: Rewire, expected: frozenset[str], *, log_path: Path | None = None
) -> dict:
    """Apply one plan, assert the result, and record what happened.

    Raises `ChainCorrupted` -- rolling the transaction back -- rather than
    committing a running order that does not hold together.
    """
    if rewire.noop:
        return {"changed": 0, "noop": rewire.noop}

    for source, target in rewire.unlink:
        tx.run(
            f"""
            MATCH (:Section {{id:$a}})-[r:{NEXT} {{campaign:$slug}}]->(:Section {{id:$b}})
            DELETE r
            """,
            {"a": source, "b": target, "slug": slug},
        )
    for source, target in rewire.link:
        tx.run(
            f"""
            MATCH (a:Section {{id:$a}}), (b:Section {{id:$b}})
            MERGE (a)-[r:{NEXT} {{campaign:$slug}}]->(b)
            SET r.plane = $plane
            """,
            {"a": source, "b": target, "slug": slug, "plane": CAMPAIGN_PLANE},
        )
    if rewire.sets_start:
        tx.run(
            f"MATCH (:Campaign {{slug:$slug}})-[r:{STARTS_AT}]->() DELETE r", {"slug": slug}
        )
        if rewire.start is not None:
            tx.run(
                f"""
                MATCH (c:Campaign {{slug:$slug}}), (s:Section {{id:$id}})
                MERGE (c)-[:{STARTS_AT}]->(s)
                """,
                {"slug": slug, "id": rewire.start},
            )

    links, start = read_chain(tx, slug)
    problems = integrity(links, start, expected)
    if problems:
        raise ChainCorrupted(slug, problems)

    record = {
        "campaign": slug,
        "unlink": [list(p) for p in rewire.unlink],
        "link": [list(p) for p in rewire.link],
        "start": rewire.start if rewire.sets_start else None,
        "sets_start": rewire.sets_start,
    }
    write_log_record(log_path or DEFAULT_LOG_PATH, record)
    return {"changed": rewire.changes, "noop": ""}


def mark_skipped(tx, slug: str, section_id: str) -> None:
    """Record that the DM cut this, as a fact and not as an absence.

    Reconciliation must tell a DM cut from a section the book gained later.
    """
    tx.run(
        f"""
        MATCH (c:Campaign {{slug:$slug}}), (s:Section {{id:$id}})
        MERGE (c)-[r:{SKIPPED}]->(s)
        SET r.plane = $plane
        """,
        {"slug": slug, "id": section_id, "plane": CAMPAIGN_PLANE},
    )


def clear_skipped(tx, slug: str, section_id: str) -> None:
    tx.run(
        f"MATCH (:Campaign {{slug:$slug}})-[r:{SKIPPED}]->(:Section {{id:$id}}) DELETE r",
        {"slug": slug, "id": section_id},
    )


def replay(path: Path) -> list[dict]:
    """Every recorded mutation, in order. The other half of recovery."""
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("skipping unreadable campaign-log line")
    return records
