"""Fold one place's duplicate nodes together, book-wide.

    uv run python -m backend.scripts.merge_duplicates                      # plan
    uv run python -m backend.scripts.merge_duplicates --apply
    uv run python -m backend.scripts.merge_duplicates --globals kftgv      # plan
    uv run python -m backend.scripts.merge_duplicates --globals kftgv --apply
    uv run python -m backend.scripts.merge_duplicates --mention-ids          # plan
    uv run python -m backend.scripts.merge_duplicates --mention-ids --apply

Default: fold one place minted twice (`duplicates.plan_merges`). `--globals`:
rescope names the book uses book-wide (`plan_globals`). `--mention-ids`: rename
mentions whose `<entity>@<section>` id went stale after coreference. Edges move
to the survivor and the loser's name becomes an alias; nothing is re-scanned.

THIS DELETES NODES: dry-run is the default (regenerable from extraction
artifacts). A book-level repair: re-run after a full re-ingest.
"""

from __future__ import annotations

import argparse
from collections import Counter

from backend.canon.aliases import normalize as normalize_alias
from backend.canon.books import SEEDS
from backend.canon.books import load as load_book
from backend.canon.duplicates import Merge, plan_globals, plan_merges
from backend.canon.lookup import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session
from backend.graph.schema import RelationshipType

_ENTITIES = "MATCH (e:Entity {plane:$plane}) RETURN e.id AS id, e.name AS name"

#: One book's entities with their mention counts; `plan_globals` keeps the most named.
#: Mentions are plane-scoped so campaign prose can't decide which canon node survives.
_BOOK_ENTITIES = """
MATCH (e:Entity {plane:$plane}) WHERE e.id STARTS WITH $prefix + ':'
OPTIONAL MATCH (e)<-[:REFERS_TO]-(m:Mention {plane:$plane})
RETURN e.id AS id, e.name AS name, count(m) AS mentions
"""

#: Fixed-type edges. `CO_OCCURS_WITH` is skipped where the mention already refers
#: to the survivor, so a place never co-occurs with itself.
_MOVE_FIXED = """
MATCH (loser:Entity {id:$loser}), (survivor:Entity {id:$survivor})
CALL (loser, survivor) {
  MATCH (m:Mention)-[r:REFERS_TO]->(loser)
  MERGE (m)-[:REFERS_TO]->(survivor)
  DELETE r
  RETURN count(*) AS mentions
}
CALL (loser, survivor) {
  MATCH (m:Mention)-[r:CO_OCCURS_WITH]->(loser)
  WHERE NOT (m)-[:REFERS_TO]->(survivor)
  MERGE (m)-[:CO_OCCURS_WITH]->(survivor)
  DELETE r
  RETURN count(*) AS pairs
}
CALL (loser, survivor) {
  MATCH (a:Alias)-[r:ALIAS_OF]->(loser)
  MERGE (a)-[:ALIAS_OF]->(survivor)
  DELETE r
  RETURN count(*) AS aliases
}
RETURN mentions, pairs, aliases
"""

#: Typed entity edges. Neo4j can't parameterise a relationship type, so it is
#: validated against `RelationshipType` before interpolation.
_TYPED_EDGES = """
MATCH (loser:Entity {id:$loser})-[r]->(far:Entity)
RETURN type(r) AS rel_type, properties(r) AS props, far.id AS far, 'out' AS direction
UNION
MATCH (far:Entity)-[r]->(loser:Entity {id:$loser})
RETURN type(r) AS rel_type, properties(r) AS props, far.id AS far, 'in' AS direction
"""


def _move_typed(tx, loser: str, survivor: str) -> int:
    """Repoint the loser's typed edges; an edge between loser and survivor is dropped."""
    rows = [dict(r) for r in tx.run(_TYPED_EDGES, {"loser": loser})]
    moved = 0
    for row in rows:
        if row["far"] == survivor:
            continue
        rel = RelationshipType(row["rel_type"])  # raises on an unknown type
        if row["direction"] == "out":
            pattern = f"(s)-[new:{rel.value}]->(f)"
        else:
            pattern = f"(f)-[new:{rel.value}]->(s)"
        tx.run(
            f"""
            MATCH (s:Entity {{id:$survivor}}), (f:Entity {{id:$far}})
            MERGE {pattern}
            SET new += $props
            """,
            {"survivor": survivor, "far": row["far"], "props": row["props"]},
        )
        moved += 1
    return moved


#: Two mentions of one entity in one section, left by repointing `REFERS_TO`.
#: Invariant: one `:Mention` per (entity, section); doubles double-count retrieval.
_DOUBLED_MENTIONS = """
MATCH (e:Entity {plane:$plane})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
WITH e, sec, collect(m) AS ms WHERE size(ms) > 1
RETURN e.id AS entity, sec.id AS section,
       [x IN ms | {id: x.id, offsets: x.offsets}] AS mentions
"""


def _fold_mentions(tx, entity: str, section: str, mentions: list[dict]) -> int:
    """Fold a section's duplicate mentions into one, unioning offsets. Returns how many went."""
    keep_id = f"{entity}@{section}"
    keep = next((m for m in mentions if m["id"] == keep_id), None) or min(
        mentions, key=lambda m: m["id"]
    )
    offsets = sorted({o for m in mentions for o in (m["offsets"] or [])})
    dropped = 0
    for mention in mentions:
        if mention["id"] == keep["id"]:
            continue
        tx.run(
            """
            MATCH (loser:Mention {id:$loser}), (keep:Mention {id:$keep})
            CALL (loser, keep) {
              MATCH (loser)-[r:CO_OCCURS_WITH]->(far:Entity)
              MERGE (keep)-[:CO_OCCURS_WITH]->(far)
              DELETE r
              RETURN count(*) AS moved
            }
            CALL (loser, keep) {
              MATCH (loser)-[r:USES_ALIAS]->(a:Alias)
              MERGE (keep)-[:USES_ALIAS]->(a)
              DELETE r
              RETURN count(*) AS spellings
            }
            RETURN moved, spellings
            """,
            {"loser": mention["id"], "keep": keep["id"]},
        )
        tx.run("MATCH (m:Mention {id:$loser}) DETACH DELETE m", {"loser": mention["id"]})
        dropped += 1
    tx.run(
        "MATCH (m:Mention {id:$keep}) SET m.offsets = $offsets, m.occurrences = $n",
        {"keep": keep["id"], "offsets": offsets, "n": len(offsets)},
    )
    # Folding can leave a mention co-occurring with its own entity.
    tx.run(
        """
        MATCH (m:Mention {id:$keep})-[r:CO_OCCURS_WITH]->(e:Entity {id:$entity})
        DELETE r
        """,
        {"keep": keep["id"], "entity": entity},
    )
    return dropped


def _apply(tx, merge: Merge, plane: str) -> dict:
    """One group, one transaction: a half-merged group must never be left behind."""
    tally = {"mentions": 0, "pairs": 0, "aliases": 0, "typed": 0, "renamed": 0}
    for loser in merge.losers:
        row = tx.run(_MOVE_FIXED, {"loser": loser, "survivor": merge.survivor}).single()
        if row:
            tally["mentions"] += row["mentions"]
            tally["pairs"] += row["pairs"]
            tally["aliases"] += row["aliases"]
        tally["typed"] += _move_typed(tx, loser, merge.survivor)

    tx.run(
        "MATCH (e:Entity {id:$survivor}) SET e.name = $name",
        {"survivor": merge.survivor, "name": merge.survivor_name},
    )
    # MERGE on `name`, the key `alias_name` constrains; most already exist.
    for alias in merge.aliases:
        tx.run(
            """
            MATCH (survivor:Entity {id:$survivor})
            MERGE (a:Alias {name:$name})
              ON CREATE SET a.normalized = $normalized, a.plane = $plane
            MERGE (a)-[:ALIAS_OF]->(survivor)
            """,
            {
                "survivor": merge.survivor,
                "normalized": normalize_alias(alias),
                "name": alias,
                "plane": plane,
            },
        )
    for loser in merge.losers:
        tx.run("MATCH (e:Entity {id:$loser}) DETACH DELETE e", {"loser": loser})

    # Moved mentions take the survivor's `<entity>@<section>` id, or a re-ingest
    # mints a second one. Skip ids already taken: those are doubles the fold handles.
    tally["renamed"] = tx.run(
        """
        MATCH (e:Entity {id:$survivor})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
        WHERE m.id <> $survivor + '@' + sec.id
          AND NOT EXISTS {
            MATCH (taken:Mention {id: $survivor + '@' + sec.id})
          }
        SET m.id = $survivor + '@' + sec.id
        RETURN count(m) AS n
        """,
        {"survivor": merge.survivor},
    ).single()["n"]
    return tally


def _rescope(tx, old: str, new: str) -> int:
    """Move the survivor and its mention ids onto the id a fresh ingest would mint.

    Call only after the doubled-mention fold: `mention_id` is unique.
    """
    if tx.run("MATCH (e:Entity {id:$new}) RETURN e", {"new": new}).single():
        raise ValueError(f"{new} already exists; {old} cannot be renamed onto it")
    row = tx.run(
        """
        MATCH (e:Entity {id:$old}) SET e.id = $new
        WITH e
        OPTIONAL MATCH (e)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
        SET m.id = $new + '@' + sec.id
        RETURN count(m) AS mentions
        """,
        {"old": old, "new": new},
    ).single()
    return row["mentions"] if row else 0


def _fold_one(tx, entity: str, plane: str) -> int:
    """Fold this entity's doubled mentions, section by section."""
    rows = [
        dict(r)
        for r in tx.run(
            """
            MATCH (e:Entity {id:$entity})<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
            WITH sec, collect(m) AS ms WHERE size(ms) > 1
            RETURN sec.id AS section, [x IN ms | {id: x.id, offsets: x.offsets}] AS mentions
            """,
            {"entity": entity},
        )
    ]
    return sum(_fold_mentions(tx, entity, r["section"], r["mentions"]) for r in rows)


def _apply_global(tx, merge: Merge, plane: str) -> dict:
    """One rescoped name, one transaction: fold, de-double, then rename."""
    tally = _apply(tx, merge, plane)
    tally["doubled"] = _fold_one(tx, merge.survivor, plane)
    tally["renamed"] = _rescope(tx, merge.survivor, merge.rescope_to)
    return tally


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually merge. Without it the plan is printed and nothing changes.",
    )
    parser.add_argument("--plane", default=CANON_PLANE)
    parser.add_argument(
        "--mention-ids",
        action="store_true",
        help="Rename mentions whose id does not spell the pair they connect.",
    )
    parser.add_argument(
        "--globals",
        metavar="BOOK",
        default="",
        help="Rescope this book's `global_names` instead of merging duplicates.",
    )
    args = parser.parse_args()

    if args.mention_ids:
        _run_mention_ids(args)
        return
    if args.globals:
        _run_globals(args)
        return

    with read_only_session() as session:
        entities = [dict(r) for r in session.run(_ENTITIES, {"plane": args.plane})]
    # Every committed scheme, not a flag: the whole plane is read.
    schemes = {s.prefix: s for s in (load_book(f) for f in sorted(SEEDS.glob("*.yaml")))}
    merges = plan_merges(entities, schemes)

    print(f"{len(entities)} entities on the {args.plane} plane")
    print(
        f"{len(merges)} groups to fold, "
        f"{sum(len(m.losers) for m in merges)} nodes to remove\n"
    )
    for merge in merges:
        print(f"  {merge.survivor_name}  ->  {merge.survivor}")
        for loser in merge.losers:
            print(f"      fold in  {loser}")
        for alias in merge.aliases:
            print(f"      alias    {alias!r}")

    if not args.apply:
        print("\nNothing changed. Re-run with --apply to merge.")
        return

    totals = {"mentions": 0, "pairs": 0, "aliases": 0, "typed": 0, "renamed": 0}
    with neo4j_session() as session:
        for merge in merges:
            tally = session.execute_write(_apply, merge, args.plane)
            for key, value in tally.items():
                totals[key] += value

        # After every merge: a mention only becomes a double once its entity folds.
        doubled = [
            dict(r) for r in session.run(_DOUBLED_MENTIONS, {"plane": args.plane})
        ]
        folded = 0
        for row in doubled:
            folded += session.execute_write(
                _fold_mentions, row["entity"], row["section"], row["mentions"]
            )

    print(
        f"\nmerged {len(merges)} groups: moved {totals['mentions']} mentions, "
        f"{totals['pairs']} co-occurrences, {totals['aliases']} aliases, "
        f"{totals['typed']} typed edges"
    )
    print(f"folded {folded} doubled mentions across {len(doubled)} sections")


#: Mentions whose id doesn't spell the pair they connect, and whether the right id is free.
_STALE_MENTIONS = """
MATCH (e:Entity)<-[:REFERS_TO]-(m:Mention)-[:IN_SECTION]->(sec:Section)
WHERE m.id <> e.id + '@' + sec.id
WITH m.id AS current, e.id + '@' + sec.id AS wanted
OPTIONAL MATCH (taken:Mention {id: wanted})
RETURN current, wanted, taken IS NOT NULL AS occupied
ORDER BY current
"""


def _run_mention_ids(args) -> None:
    with read_only_session() as session:
        rows = [dict(r) for r in session.run(_STALE_MENTIONS)]

    blocked = [r for r in rows if r["occupied"]]
    # Two stale mentions wanting one id are blocked too.
    wanted = Counter(r["wanted"] for r in rows if not r["occupied"])
    contested = {name for name, n in wanted.items() if n > 1}
    movable = [
        r for r in rows if not r["occupied"] and r["wanted"] not in contested
    ]

    print(f"{len(rows)} mentions whose id does not spell the pair they connect")
    print(f"  {len(movable)} can be renamed")
    print(f"  {len(blocked)} blocked: the correct id already exists")
    print(f"  {sum(wanted[c] for c in contested)} blocked: two of them want one id\n")
    for row in movable[:5]:
        print(f"  {row['current']}\n    -> {row['wanted']}")
    if len(movable) > 5:
        print(f"  ... and {len(movable) - 5} more")
    for row in blocked[:5]:
        print(f"  BLOCKED {row['current']} (wants {row['wanted']}, taken)")

    if not args.apply:
        print("\nNothing changed. Re-run with --apply to rename.")
        return

    renamed = 0
    with neo4j_session() as session:
        for row in movable:
            renamed += session.run(
                "MATCH (m:Mention {id:$old}) SET m.id = $new RETURN count(m) AS n",
                {"old": row["current"], "new": row["wanted"]},
            ).single()["n"]
    print(f"\nrenamed {renamed}; left {len(rows) - renamed} for a human to look at")


def _run_globals(args) -> None:
    scheme = load_book(SEEDS / f"{args.globals}.yaml")
    with read_only_session() as session:
        entities = [
            dict(r)
            for r in session.run(
                _BOOK_ENTITIES, {"plane": args.plane, "prefix": scheme.prefix}
            )
        ]
    merges = plan_globals(entities, scheme)

    print(f"{len(entities)} {scheme.prefix} entities, {len(scheme.global_names)} names")
    print(f"the book calls book-wide; {len(merges)} to rescope\n")
    for merge in merges:
        print(f"  {merge.survivor_name}  ->  {merge.rescope_to}")
        print(f"      keep     {merge.survivor}")
        for loser in merge.losers:
            print(f"      fold in  {loser}")

    if not args.apply:
        print("\nNothing changed. Re-run with --apply to rescope.")
        return

    totals = {"mentions": 0, "typed": 0, "doubled": 0, "renamed": 0}
    with neo4j_session() as session:
        for merge in merges:
            tally = session.execute_write(_apply_global, merge, args.plane)
            for key in totals:
                totals[key] += tally.get(key, 0)
    print(
        f"\nrescoped {len(merges)} names: moved {totals['mentions']} mentions and "
        f"{totals['typed']} typed edges, folded {totals['doubled']} doubled "
        f"mentions, renamed {totals['renamed']} mention ids"
    )


if __name__ == "__main__":
    main()
