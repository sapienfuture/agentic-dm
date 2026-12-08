"""Carry newly authored aliases into a graph whose chapters are already written.

    uv run python -m backend.scripts.sync_authored_aliases            # report
    uv run python -m backend.scripts.sync_authored_aliases --apply

Aliases only (a chapter re-write changes canon, gate G6); new spellings' mentions wait."""

from __future__ import annotations

from backend.canon.aliases import plan_aliases, write_aliases
from backend.canon.ids import CANON_PLANE
from backend.canon.seed_loader import load_aliases
from backend.scripts._common import add_write_mode, neo4j_session, script_parser

ENTITIES = """
MATCH (e:Entity {plane:$plane})
WHERE e.name IS NOT NULL AND trim(e.name) <> ''
RETURN e.id AS id, e.name AS name
"""

EXISTING = """
MATCH (a:Alias)-[:ALIAS_OF]->(e:Entity {plane:$plane})
RETURN a.name AS name, e.id AS id
"""


def sync(session, *, dry_run: bool = False) -> list[tuple[str, str]]:
    """Write every authored (entity, spelling) pair the graph is missing; return them."""
    authored = load_aliases()
    entities = [(row["id"], row["name"]) for row in session.run(ENTITIES, plane=CANON_PLANE)]
    planned = plan_aliases(entities, authored)

    have = {(row["id"], row["name"]) for row in session.run(EXISTING, plane=CANON_PLANE)}
    missing = [a for a in planned if (a.entity_id, a.name) not in have]

    if not dry_run:
        session.execute_write(lambda tx: write_aliases(tx, missing, plane=CANON_PLANE))
    return [(a.name, a.entity_id) for a in missing]


def main(argv: list[str] | None = None) -> int:
    parser = script_parser(__doc__)
    add_write_mode(parser, "Write the missing aliases")
    args = parser.parse_args(argv)

    with neo4j_session() as session:
        missing = sync(session, dry_run=not args.apply)

    verb = "added" if args.apply else "would add"
    for name, entity_id in sorted(missing):
        print(f"  {verb}: {name!r} -> {entity_id}")
    tail = "added" if args.apply else "missing"
    print(f"  {len(missing)} alias{'' if len(missing) == 1 else 'es'} {tail}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
