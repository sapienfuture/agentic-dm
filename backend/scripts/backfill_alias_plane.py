"""Give aliases written before the one alias writer the plane fields it now sets.

    uv run python -m backend.scripts.backfill_alias_plane            # report only
    uv run python -m backend.scripts.backfill_alias_plane --apply

The book writer used to leave `a.plane` off canon aliases, and homebrew, merge
and split left `r.plane` off `ALIAS_OF`. Campaign delete sweeps orphan aliases
by `a.plane`, so a plane-less alias is never cleaned up by anything.

Fills only what is missing, never rewrites a value:
- `a.plane = 'canon'` on a plane-less alias that names at least one canon entity
  (every plane-less alias came from a canon writer); any other is reported.
- `r.plane` = the entity's plane on an `ALIAS_OF` without one, which is what the
  writer of that edge would have set.

Report-only by default. Seth runs `--apply`; CI never does.
"""

from __future__ import annotations

import argparse

from backend.core.database import neo4j_session

CANON_PLANE = "canon"

_NODES = """
MATCH (a:Alias) WHERE a.plane IS NULL
OPTIONAL MATCH (a)-[:ALIAS_OF]->(c:Entity {plane:$canon})
WITH a, count(c) AS canon_targets
RETURN sum(CASE WHEN canon_targets > 0 THEN 1 ELSE 0 END) AS fillable,
       sum(CASE WHEN canon_targets = 0 THEN 1 ELSE 0 END) AS left_alone
"""

_EDGES = """
MATCH (:Alias)-[r:ALIAS_OF]->(e:Entity)
WHERE r.plane IS NULL AND e.plane IS NOT NULL
RETURN count(r) AS fillable
"""

_FILL_NODES = """
MATCH (a:Alias) WHERE a.plane IS NULL AND (a)-[:ALIAS_OF]->(:Entity {plane:$canon})
SET a.plane = $canon
RETURN count(a) AS n
"""

_FILL_EDGES = """
MATCH (:Alias)-[r:ALIAS_OF]->(e:Entity)
WHERE r.plane IS NULL AND e.plane IS NOT NULL
SET r.plane = e.plane
RETURN count(r) AS n
"""


def report(session) -> dict:
    nodes = session.run(_NODES, {"canon": CANON_PLANE}).single()
    edges = session.run(_EDGES).single()
    return {
        "alias_nodes_to_fill": nodes["fillable"] or 0,
        "alias_nodes_left_alone": nodes["left_alone"] or 0,
        "alias_edges_to_fill": edges["fillable"] or 0,
    }


def apply(tx) -> dict:
    return {
        "alias_nodes_filled": tx.run(_FILL_NODES, {"canon": CANON_PLANE}).single()["n"],
        "alias_edges_filled": tx.run(_FILL_EDGES).single()["n"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true",
                        help="Write the missing planes. Without it, only report.")
    args = parser.parse_args()
    with neo4j_session() as session:
        for key, value in report(session).items():
            print(f"  {key}: {value}")
        if args.apply:
            for key, value in session.execute_write(apply).items():
                print(f"  {key}: {value}")
        else:
            print("  report only; pass --apply to write")


if __name__ == "__main__":
    main()
