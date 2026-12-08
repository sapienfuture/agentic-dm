"""Pull one entity back out of another it was wrongly merged into.

    uv run python -m backend.scripts.split_entity \
        --from kftgv:prisoner-13:axebreaker-dwarves \
        --name "Varrin Axebreaker" --label NPC \
        --aliases Varrin --aliases "Varrin Axebreaker" \
        --relate MEMBER_OF --move-edge GAVE_QUEST                 # plan
    uv run python -m backend.scripts.split_entity ... --apply

The inverse of `merge_duplicates`, which leaves nothing to un-fold. Deletes only
mis-attributed mentions: `write_canon --replace` would destroy the DM's running order.
Decides from section text, not `display_name`; a section naming both keeps both.
Dry-run by default; `--apply` deletes. Which typed edges move (`--move-edge`) is a human's call.
Fix `data/aliases/<book>.yaml` first, or re-applying it undoes this.
"""

from __future__ import annotations

import argparse
import re
import sys

from backend.canon.assembler import slugify
from backend.core.database import neo4j_session, read_only_session
from backend.graph.schema import LAYER_MAP, RelationshipType

#: The source's typed edges. Neo4j can't parameterise a type, so it is interpolated
#: only after a check against `RelationshipType`.
_TYPED_EDGES = """
MATCH (src:Entity {id:$source})-[r]->(far:Entity)
WHERE type(r) IN $types
RETURN type(r) AS rel_type, properties(r) AS props, far.id AS far, 'out' AS direction
UNION
MATCH (far:Entity)-[r]->(src:Entity {id:$source})
WHERE type(r) IN $types
RETURN type(r) AS rel_type, properties(r) AS props, far.id AS far, 'in' AS direction
"""

_MENTIONS = """
MATCH (m:Mention)-[:REFERS_TO]->(:Entity {id:$source})
MATCH (m)-[:IN_SECTION]->(sec:Section)
RETURN m.id AS mid, properties(m) AS props, sec.id AS sec, sec.text AS text
ORDER BY sec.id
"""


def names_present(text: str, surfaces: list[str], kept: list[str]) -> tuple[bool, bool]:
    """Which side's names this text actually uses, longest name winning.

    One scan, longest name first, so a short name never matches inside a longer one.
    """
    ordered = sorted(
        [(s, True) for s in surfaces] + [(k, False) for k in kept],
        key=lambda pair: -len(pair[0]),
    )
    if not ordered:
        return False, False
    lookup = {s.casefold(): mine for s, mine in ordered}
    pattern = re.compile(
        "|".join(re.escape(s) for s, _ in ordered), re.IGNORECASE
    )
    mine = theirs = False
    for match in pattern.finditer(text or ""):
        if lookup.get(match.group(0).casefold(), False):
            mine = True
        else:
            theirs = True
    return mine, theirs


def plan(rows: list[dict], surfaces: list[str], kept: list[str]) -> dict:
    """Which sections name the thing being split out, which name what is left.

    `kept` is what the original entity still answers to. A section naming neither is left alone.
    """
    out: dict[str, list[dict]] = {"moves": [], "stays": [], "both": [], "neither": []}
    for row in rows:
        mine, theirs = names_present(row["text"] or "", surfaces, kept)
        key = ("both" if mine and theirs
               else "moves" if mine
               else "stays" if theirs else "neither")
        out[key].append(row)
    return out


def _write(tx, args, grouped: dict, edges: list[dict]) -> tuple[int, int, int]:
    tx.run(
        """
        MATCH (src:Entity {id:$source})
        MERGE (e:Entity {id:$new})
        ON CREATE SET e.name = $name, e.plane = src.plane,
                      e.chapter_slug = src.chapter_slug, e.status = src.status
        """,
        {"source": args.source, "new": args.new_id, "name": args.name},
    )
    # The label is interpolated, so it is checked against the enum first.
    tx.run(f"MATCH (e:Entity {{id:$new}}) SET e:{args.label}", {"new": args.new_id})
    for alias in args.aliases:
        tx.run(
            """
            MATCH (a:Alias {name:$alias})-[r:ALIAS_OF]->(:Entity {id:$source})
            MATCH (e:Entity {id:$new})
            MERGE (a)-[moved:ALIAS_OF]->(e)
            SET moved.plane = coalesce(moved.plane, r.plane)
            DELETE r
            """,
            {"alias": alias, "source": args.source, "new": args.new_id},
        )
    created = 0
    for row in grouped["moves"] + grouped["both"]:
        tx.run(
            """
            MATCH (e:Entity {id:$new}), (sec:Section {id:$sec})
            MERGE (m:Mention {id:$mid})
            SET m += $props, m.id = $mid, m.display_name = $name
            MERGE (m)-[:REFERS_TO]->(e)
            MERGE (m)-[:IN_SECTION]->(sec)
            """,
            {
                "new": args.new_id, "sec": row["sec"], "name": args.name,
                # `id` and `display_name` are set above, not copied from the source.
                "mid": f"{args.new_id}@{row['sec']}",
                "props": {k: v for k, v in row["props"].items()
                          if k not in ("id", "display_name")},
            },
        )
        created += 1
    removed = 0
    for row in grouped["moves"]:
        removed += tx.run(
            "MATCH (m:Mention {id:$mid}) DETACH DELETE m RETURN count(m) AS n",
            {"mid": row["mid"]},
        ).single()["n"]
    moved = 0
    for row in edges:
        # An edge joining the two is dropped, not moved, or it becomes a self-edge.
        if row["far"] in (args.new_id, args.source):
            continue
        rel = RelationshipType(row["rel_type"])
        pattern = ("(e)-[new:%s]->(f)" if row["direction"] == "out"
                   else "(f)-[new:%s]->(e)") % rel.value
        tx.run(
            f"""
            MATCH (e:Entity {{id:$new}}), (f:Entity {{id:$far}})
            MERGE {pattern}
            SET new += $props
            """,
            {"new": args.new_id, "far": row["far"], "props": row["props"]},
        )
        # Deleted from the source, not left beside the copy.
        direction = ("(src)-[r:%s]->(f)" if row["direction"] == "out"
                     else "(f)-[r:%s]->(src)") % rel.value
        tx.run(
            f"MATCH (src:Entity {{id:$source}}), (f:Entity {{id:$far}}) "
            f"MATCH {direction} DELETE r",
            {"source": args.source, "far": row["far"]},
        )
        moved += 1
    if args.relate:
        layer = LAYER_MAP.get(RelationshipType(args.relate))
        tx.run(
            f"""
            MATCH (e:Entity {{id:$new}}), (src:Entity {{id:$source}})
            MERGE (e)-[r:{args.relate}]->(src)
            ON CREATE SET r.plane = src.plane, r.chapter_slug = src.chapter_slug,
                          r.status = 'proposed', r.layer = $layer,
                          r.evidence = $evidence
            """,
            {"new": args.new_id, "source": args.source,
             "layer": layer.value if layer else "",
             # Stamps its provenance: a person decided it, no sentence of the book did.
             "evidence": f"proposed by split_entity, pulling {args.name!r} out "
                         f"of {args.source}"},
        )
    return created, removed, moved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="source", required=True,
                        help="Entity id the merge left everything in")
    parser.add_argument("--name", required=True, help="Name of the entity being pulled out")
    parser.add_argument("--id", dest="new_id", default="",
                        help="Id for it. Defaults to the source's prefix plus a slug of --name.")
    parser.add_argument("--label", required=True,
                        help="Its type: NPC, FACTION, LOCATION, ITEM, ...")
    parser.add_argument("--aliases", action="append", default=[],
                        help="A spelling that belongs to it, not the source. Repeatable.")
    parser.add_argument("--relate", default="",
                        help="Relationship to write from the new entity back to the source, "
                             "e.g. MEMBER_OF. Written `proposed`, like any derived edge.")
    parser.add_argument("--move-edge", action="append", default=[], metavar="TYPE",
                        help="Move the source's edges of this type to the new entity, "
                             "in both directions and with their properties. Repeatable. "
                             "Which edges belong to which is a human's call, not a "
                             "heuristic's.")
    parser.add_argument("--apply", action="store_true",
                        help="Actually split. Without it the plan is printed and nothing changes.")
    args = parser.parse_args()

    for rel in ([args.relate] if args.relate else []) + args.move_edge:
        try:
            RelationshipType(rel)
        except ValueError:
            sys.exit(f"{rel} is not a relationship this graph writes")
    if not args.new_id:
        # The book's own slugify, so the id matches what the graph would mint.
        args.new_id = args.source.rsplit(":", 1)[0] + ":" + slugify(args.name)
    surfaces = args.aliases or [args.name]

    with read_only_session() as session:
        rows = [dict(r) for r in session.run(_MENTIONS, {"source": args.source})]
        edges = [
            dict(r)
            for r in session.run(
                _TYPED_EDGES, {"source": args.source, "types": args.move_edge}
            )
        ] if args.move_edge else []
        kept = [
            r["name"]
            for r in session.run(
                "MATCH (a:Alias)-[:ALIAS_OF]->(:Entity {id:$source}) RETURN a.name AS name",
                {"source": args.source},
            )
            if r["name"] not in surfaces
        ]
    if not rows:
        sys.exit(f"no mentions on {args.source} -- is that the right id?")

    grouped = plan(rows, surfaces, kept)
    print(f"  {args.source}")
    print(f"    still answers to: {kept}")
    print(f"  -> {args.new_id}  ({args.label})")
    print(f"    takes: {surfaces}")
    for key, label in (("moves", "sections naming only the new one"),
                       ("both", "naming both (the new one gains, the source keeps)"),
                       ("stays", "naming only the source"),
                       ("neither", "naming neither -- left alone")):
        rows_ = grouped[key]
        print(f"    {label:52} {len(rows_):3}  "
              f"{[r['sec'].split('#')[-1] for r in rows_]}")
    print(f"    mentions to create: {len(grouped['moves']) + len(grouped['both'])}, "
          f"to remove from the source: {len(grouped['moves'])}")
    for row in edges:
        arrow = "->" if row["direction"] == "out" else "<-"
        print(f"    moves edge: ({args.name}) -[{row['rel_type']}]{arrow} {row['far']}")
    if args.move_edge and not edges:
        print(f"    moves edge: none of type {args.move_edge} on the source")
    if args.relate:
        print(f"    edge: ({args.name}) -[{args.relate}]-> (the source), proposed")
    if not args.apply:
        print("\n  dry run: nothing written. Re-run with --apply.")
        return

    with neo4j_session() as session:
        created, removed, moved = session.execute_write(
            lambda tx: _write(tx, args, grouped, edges)
        )
    print(f"\n  wrote {args.name}: {created} mentions created, {removed} removed, "
          f"{moved} edges moved")


if __name__ == "__main__":
    main()
