"""Remove a campaign and everything it ever wrote.

    uv run python -m backend.scripts.delete_campaign --slug qa-scratch
    uv run python -m backend.scripts.delete_campaign --slug qa-scratch --apply

Also removes campaign edges between canon nodes (e.g. `NEXT` links), which
deleting the `:Campaign` node alone leaves behind. Canon is never mutated.

DELETES THE DM'S OWN WRITING, which no re-ingest brings back: dry-run is the
default, and the development database needs Seth's go.
"""

from __future__ import annotations

import argparse
import sys

from backend.campaign import store
from backend.core.database import neo4j_session, read_only_session

_SURVEY = """
MATCH (c:Campaign {slug:$slug})
OPTIONAL MATCH (e:Entity {plane:'campaign', campaign:$slug})
OPTIONAL MATCH (s:Section {plane:'campaign', campaign:$slug})
OPTIONAL MATCH (m:Mention {campaign:$slug})
RETURN c.name AS name, count(DISTINCT e) AS entities,
       count(DISTINCT s) AS sections, count(DISTINCT m) AS mentions
"""

#: DM-written prose, counted apart from nodes: it is what can't be recovered.
_WRITING = """
MATCH (s:Section {plane:'campaign', campaign:$slug})
RETURN count(s) AS sections, sum(size(coalesce(s.text,''))) AS characters
"""

_RELS = "MATCH ()-[r]->() WHERE r.campaign = $slug RETURN count(r) AS n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slug", required=True, help="the campaign to remove")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete. Without it the plan is printed and nothing changes.",
    )
    args = parser.parse_args()

    with read_only_session() as session:
        row = session.run(_SURVEY, {"slug": args.slug}).single()
        if row is None:
            print(f"no campaign {args.slug!r}")
            return 1
        writing = session.run(_WRITING, {"slug": args.slug}).single()
        rels = session.run(_RELS, {"slug": args.slug}).single()["n"]

    found = dict(row)
    print(f"{args.slug} ({found['name']})")
    print(f"  {found['entities']} entities, {found['sections']} sections, "
          f"{found['mentions']} mentions")
    print(f"  {rels} relationships, including the running order over the book")
    if writing["characters"]:
        print(f"  {writing['characters']:,} characters of prose the DM wrote -- "
              "no re-ingest brings this back")

    if not args.apply:
        print("\nNothing changed. Re-run with --apply to delete.")
        return 0

    with neo4j_session() as session:
        counts = session.execute_write(store.delete_campaign, args.slug)
    print("\nremoved " + ", ".join(f"{v} {k}" for k, v in counts.items()))

    # Stated, not assumed: the book is untouched.
    with read_only_session() as session:
        left = session.run(
            "MATCH (n) WHERE n.campaign = $slug RETURN count(n) AS n", {"slug": args.slug}
        ).single()["n"]
        canon = session.run(
            "MATCH (s:Section {plane:'canon'}) RETURN count(s) AS n"
        ).single()["n"]
    print(f"  {left} nodes left carrying that slug; {canon} canon sections untouched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
