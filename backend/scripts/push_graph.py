"""Copy the graph to a deployed Neo4j, over bolt.

    uv run python -m backend.scripts.push_graph --to bolt+s://host:7687 --apply

Over bolt because a dump/restore needs shell access on the host. Nodes are
keyed by a temporary `_import_id` (source elementId), not `id`, because many
nodes (every Alias) have no `id`.

A DEPLOY: needs Seth's go. Dry run unless `--apply`; a non-empty target is
refused unless `--wipe`, which is unrecoverable.
"""

from __future__ import annotations

import argparse
import os
import sys

from neo4j import GraphDatabase

from backend.core.config import settings
from backend.core.database import read_only_session
from backend.graph.schema import GRAPH_SCHEMA

#: Scaffolding for joining endpoints; removed after the copy.
KEY = "_import_id"

#: Rows per write, sized for a free-tier host's transaction limits.
BATCH = 500


def _chunks(rows: list, size: int = BATCH):
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def read_source() -> tuple[list[dict], list[dict]]:
    """Every node and relationship, keyed by source elementId."""
    with read_only_session() as session:
        nodes = [
            {"key": r["key"], "labels": r["labels"], "props": dict(r["props"])}
            for r in session.run(
                "MATCH (n) RETURN elementId(n) AS key, labels(n) AS labels, "
                "properties(n) AS props"
            )
        ]
        edges = [
            {
                "a": r["a"],
                "b": r["b"],
                "type": r["type"],
                "props": dict(r["props"]),
            }
            for r in session.run(
                "MATCH (a)-[r]->(b) RETURN elementId(a) AS a, elementId(b) AS b, "
                "type(r) AS type, properties(r) AS props"
            )
        ]
    return nodes, edges


def push(session, nodes: list[dict], edges: list[dict], wipe: bool) -> None:
    if wipe:
        # In batches: one full-graph `DETACH DELETE` exhausts a small host's heap.
        while True:
            gone = session.run(
                "MATCH (n) WITH n LIMIT 10000 DETACH DELETE n RETURN count(n) AS c"
            ).single()["c"]
            print(f"  wiped {gone}")
            if gone == 0:
                break

    for ddl in GRAPH_SCHEMA.get("constraints", []) + GRAPH_SCHEMA.get("indexes", []):
        session.run(ddl)
    print(f"  schema: {len(GRAPH_SCHEMA.get('constraints', []))} constraints, "
          f"{len(GRAPH_SCHEMA.get('indexes', []))} indexes")

    # Required: without this index every relationship scans every node.
    session.run(f"CREATE INDEX import_key IF NOT EXISTS FOR (n:_Imported) ON (n.{KEY})")

    # Grouped by label set: Cypher can't parameterise labels.
    by_labels: dict[tuple[str, ...], list[dict]] = {}
    for node in nodes:
        by_labels.setdefault(tuple(sorted(node["labels"])), []).append(node)

    written = 0
    for labels, group in by_labels.items():
        tags = "".join(f":`{label}`" for label in labels)
        for batch in _chunks(group):
            session.run(
                f"UNWIND $rows AS row CREATE (n:_Imported{tags}) "
                f"SET n = row.props, n.{KEY} = row.key",
                rows=batch,
            )
            written += len(batch)
    print(f"  nodes: {written} in {len(by_labels)} label set(s)")

    by_type: dict[str, list[dict]] = {}
    for edge in edges:
        by_type.setdefault(edge["type"], []).append(edge)

    linked = 0
    for rel_type, group in by_type.items():
        for batch in _chunks(group):
            result = session.run(
                f"UNWIND $rows AS row "
                f"MATCH (a:_Imported {{{KEY}: row.a}}), (b:_Imported {{{KEY}: row.b}}) "
                f"CREATE (a)-[r:`{rel_type}`]->(b) SET r = row.props "
                f"RETURN count(r) AS c",
                rows=batch,
            ).single()
            linked += result["c"]
    print(f"  relationships: {linked} in {len(by_type)} type(s)")

    # Never silent: a copy that quietly loses edges answers wrongly.
    if linked != len(edges):
        print(f"  WARNING: {len(edges) - linked} relationship(s) found no endpoint")

    # Remove the `_Imported` / `_import_id` scaffolding.
    while True:
        stripped = session.run(
            f"MATCH (n:_Imported) WITH n LIMIT 10000 "
            f"REMOVE n:_Imported, n.{KEY} RETURN count(n) AS c"
        ).single()["c"]
        if stripped == 0:
            break
    session.run("DROP INDEX import_key IF EXISTS")
    print("  scaffolding removed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--to", default=os.environ.get("TARGET_NEO4J_URI", ""),
                        help="Target bolt URI. Or TARGET_NEO4J_URI.")
    parser.add_argument("--to-user", default=os.environ.get("TARGET_NEO4J_USER", "neo4j"))
    parser.add_argument("--to-password",
                        default=os.environ.get("TARGET_NEO4J_PASSWORD", ""))
    parser.add_argument("--apply", action="store_true",
                        help="Actually write. Without this, nothing is sent.")
    parser.add_argument("--wipe", action="store_true",
                        help="Delete everything on the target first.")
    args = parser.parse_args()

    if not args.to or not args.to_password:
        print("need --to and --to-password (or TARGET_NEO4J_*)", file=sys.stderr)
        return 2

    # Guard: a typo here would overwrite the source graph, unrecoverably with --wipe.
    if args.to == settings.neo4j_uri:
        print(f"--to is the SOURCE ({settings.neo4j_uri}); refusing", file=sys.stderr)
        return 2

    nodes, edges = read_source()
    print(f"source: {len(nodes)} nodes, {len(edges)} relationships "
          f"({settings.neo4j_uri})")

    driver = GraphDatabase.driver(args.to, auth=(args.to_user, args.to_password))
    try:
        with driver.session() as session:
            standing = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
            print(f"target: {standing} nodes ({args.to})")

            if standing and not args.wipe:
                print("\ntarget is not empty. --wipe to replace it, or point "
                      "somewhere else.", file=sys.stderr)
                return 1

            if not args.apply:
                print(f"\ndry run. --apply to write {len(nodes)} nodes and "
                      f"{len(edges)} relationships"
                      + (f", replacing {standing}" if standing else "") + ".")
                return 0

            push(session, nodes, edges, wipe=bool(standing and args.wipe))

            after = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
            rels = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
            print(f"\ntarget now holds {after} nodes, {rels} relationships")
            if after != len(nodes) or rels != len(edges):
                print("WARNING: that does not match the source", file=sys.stderr)
                return 1
    finally:
        driver.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
