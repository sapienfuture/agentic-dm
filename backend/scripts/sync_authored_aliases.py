"""Carry newly authored aliases into a graph whose chapters are already written.

    uv run python -m backend.scripts.sync_authored_aliases --dry-run
    uv run python -m backend.scripts.sync_authored_aliases

Adds alias nodes and `ALIAS_OF` edges and nothing else, since a chapter
re-write changes canon (gate G6). Fixes name resolution now; mentions under the
new spelling wait for the next full write, because this does not re-scan.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

from backend.canon.aliases import plan_aliases
from backend.canon.seed_loader import load_aliases
from backend.canon.writer import CANON_PLANE

ENTITIES = """
MATCH (e:Entity {plane:$plane})
WHERE e.name IS NOT NULL AND trim(e.name) <> ''
RETURN e.id AS id, e.name AS name
"""

#: MERGE on the surface form, as `_write_alias` does, so both converge on one node.
WRITE = """
MATCH (e:Entity {id:$entity_id})
MERGE (a:Alias {name:$name})
SET a.normalized = $normalized, a.display_name = $name
MERGE (a)-[r:ALIAS_OF]->(e)
SET r.plane = $plane
RETURN count(a) AS c
"""

EXISTING = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity {plane:$plane})
RETURN a.name AS name, e.id AS id
"""


def sync(session, *, dry_run: bool = False) -> list[tuple[str, str]]:
    """Write every authored (entity, spelling) pair the graph is missing.

    Returns the pairs so a person can read the new spellings, not just a count.
    """
    authored = load_aliases()
    entities = [(row["id"], row["name"]) for row in session.run(ENTITIES, plane=CANON_PLANE)]
    planned = plan_aliases(entities, authored)

    have = {(row["id"], row["name"]) for row in session.run(EXISTING, plane=CANON_PLANE)}
    missing = [a for a in planned if (a.entity_id, a.name) not in have]

    if not dry_run:
        for alias in missing:
            session.run(
                WRITE,
                {
                    "entity_id": alias.entity_id,
                    "name": alias.name,
                    "normalized": alias.normalized,
                    "plane": CANON_PLANE,
                },
            )
    return [(a.name, a.entity_id) for a in missing]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    load_dotenv(Path.cwd() / ".env")
    driver = GraphDatabase.driver(
        os.getenv("NEO4J_URI", "bolt://localhost:7687"),
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD")),
    )
    try:
        with driver.session() as session:
            missing = sync(session, dry_run=args.dry_run)
    finally:
        driver.close()

    verb = "would add" if args.dry_run else "added"
    for name, entity_id in sorted(missing):
        print(f"  {verb}: {name!r} -> {entity_id}")
    tail = "missing" if args.dry_run else "added"
    print(f"  {len(missing)} alias{'' if len(missing) == 1 else 'es'} {tail}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
