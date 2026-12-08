#!/usr/bin/env python3
"""Put the graph's constraints and indexes in place.

    uv run python -m backend.scripts.apply_schema

Without these a duplicate id silently doubles a node, and tests asserting refusal
assert nothing. Idempotent: every statement is `IF NOT EXISTS`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.core.database import neo4j_session
from backend.graph.schema import GRAPH_SCHEMA, SECTION_TEXT_ANALYZER


def rebuild_stale_text_index(session) -> bool:
    """Drop `section_text` if its analyzer is stale, since `IF NOT EXISTS` won't change it."""
    row = session.run(
        "SHOW FULLTEXT INDEXES YIELD name, options WHERE name = 'section_text' "
        "RETURN options.indexConfig['fulltext.analyzer'] AS analyzer"
    ).single()
    if row is None or row["analyzer"] == SECTION_TEXT_ANALYZER:
        return False
    session.run("DROP INDEX section_text").consume()
    return True


def main() -> int:
    applied, failed = 0, []
    with neo4j_session() as session:
        if rebuild_stale_text_index(session):
            print("  rebuilding section_text")
        for kind in ("constraints", "indexes"):
            for statement in GRAPH_SCHEMA.get(kind, []):
                try:
                    session.run(statement).consume()
                    applied += 1
                except Exception as bad:  # noqa: BLE001
                    # Counted, never silent: full-text indexes may need a plugin.
                    failed.append((statement.split()[2], str(bad).split("\n")[0]))
    print(f"  applied {applied}")
    for name, why in failed:
        print(f"  skipped {name}: {why[:90]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
