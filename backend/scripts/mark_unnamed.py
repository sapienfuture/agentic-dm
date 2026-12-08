"""Record on each canon entity whether the book actually names it.

    uv run python -m backend.scripts.mark_unnamed            # plan
    uv run python -m backend.scripts.mark_unnamed --apply

Keeps canon entities with no mention instead of deleting them, and records the
fact (`schema.NAMED_BY_BOOK`). Sets False and clears, never sets True; a stale mark
is cleared once an entity earns a mention. Only canon-plane mentions count: a
campaign-plane `expand` mention must not lend a node the book's authority.
Touches one property on canon entities, nothing else.
"""

from __future__ import annotations

import argparse

from backend.canon.writer import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session
from backend.graph.schema import NAMED_BY_BOOK

#: Unmarked and unnamed: the rows the invariant fails on.
TO_MARK = f"""
MATCH (e:Entity {{plane:$plane}})
WHERE NOT (e)<-[:REFERS_TO]-(:Mention {{plane:$plane}}) AND e.{NAMED_BY_BOOK} IS NULL
  AND ($prefix = '' OR e.id STARTS WITH $prefix)
RETURN e.id AS id, e.name AS name,
       [l IN labels(e) WHERE l <> 'Entity'] AS kind
ORDER BY e.id
"""

#: Marked but named after all: the mark went stale.
TO_CLEAR = f"""
MATCH (e:Entity {{plane:$plane}})<-[:REFERS_TO]-(:Mention {{plane:$plane}})
WHERE e.{NAMED_BY_BOOK} IS NOT NULL
  AND ($prefix = '' OR e.id STARTS WITH $prefix)
// DISTINCT BECAUSE THE JOIN IS ONE ROW PER MENTION. Without it four entities
// holding eleven mentions between them were reported as eleven entities, and
// the write then cleared four -- a count that described the join rather than
// the work, the same way `check_invariants` once described its LIMIT.
RETURN DISTINCT e.id AS id, e.name AS name,
       [l IN labels(e) WHERE l <> 'Entity'] AS kind
ORDER BY e.id
"""

MARK = f"""
MATCH (e:Entity {{plane:$plane}}) WHERE e.id IN $ids
  AND NOT (e)<-[:REFERS_TO]-(:Mention {{plane:$plane}})
SET e.{NAMED_BY_BOOK} = false
RETURN count(*) AS n
"""

CLEAR = f"""
MATCH (e:Entity {{plane:$plane}}) WHERE e.id IN $ids
  AND (e)<-[:REFERS_TO]-(:Mention {{plane:$plane}})
REMOVE e.{NAMED_BY_BOOK}
RETURN count(*) AS n
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", default="", help="Book slug, e.g. kftgv. "
                        "Omitted means every book.")
    parser.add_argument("--plane", default=CANON_PLANE)
    parser.add_argument("--apply", action="store_true",
                        help="Without this nothing is written.")
    args = parser.parse_args()

    params = {"plane": args.plane, "prefix": f"{args.book}:" if args.book else ""}
    with read_only_session() as session:
        mark = [dict(r) for r in session.run(TO_MARK, params)]
        clear = [dict(r) for r in session.run(TO_CLEAR, params)]

    where = args.book or "every book"
    print(f"{where}:")
    print(f"  {len(mark)} entities no section names, not yet saying so")
    print(f"  {len(clear)} marked entities that a mention now names")
    for row in mark[:15]:
        kind = row["kind"][0] if row["kind"] else "-"
        print(f"    mark   {kind:9} {row['name']!r}")
    if len(mark) > 15:
        print(f"           ... and {len(mark) - 15} more")
    for row in clear[:15]:
        print(f"    clear  {row['name']!r}")

    if not args.apply:
        print("\n  Nothing was written. Re-run with --apply.")
        return 0

    # The predicate is restated in the write: read and write are separate transactions.
    with neo4j_session() as session:
        marked = session.run(
            MARK, {"plane": args.plane, "ids": [r["id"] for r in mark]}
        ).single()["n"] if mark else 0
        cleared = session.run(
            CLEAR, {"plane": args.plane, "ids": [r["id"] for r in clear]}
        ).single()["n"] if clear else 0

    print(f"\n  marked {marked}, cleared {cleared}")
    if marked != len(mark) or cleared != len(clear):
        print("  the difference gained or lost a mention between "
              "the read and the write, and was left alone")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
