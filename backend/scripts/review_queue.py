#!/usr/bin/env python3
"""Print one chapter's UNVETTED canon for a human to read at gate G3.

The pipeline's only precision gate. Accepted (derived) edges are omitted to
save reviewer attention. Grouped by relationship type, conflicts first.

    uv run python -m backend.scripts.review_queue the-village-of-barovia
"""

import argparse
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.canon.writer import ACCEPTED, CANON_PLANE, CONFLICTED
from backend.core.database import neo4j_session

#: Evidence spans are wrapped, never truncated: the span is what is reviewed.
WRAP = 96


def fetch_rows(session, chapter_slug: str) -> list[dict]:
    """Every non-accepted canon edge of one chapter, with its evidence.

    Plane-scoped too: campaign play may carry a chapter slug but is not canon.
    """
    return [
        dict(record)
        for record in session.run(
            """
            MATCH (a:Entity)-[r]->(b:Entity)
            WHERE r.chapter_slug = $slug AND r.plane = $plane AND r.status <> $accepted
            RETURN type(r) AS rel_type,
                   a.name AS source, b.name AS target,
                   r.status AS status, r.evidence AS evidence,
                   r.conflict AS conflict, r.votes AS votes,
                   r.section_heading AS section_heading,
                   r.endpoint_resolved AS endpoint_resolved
            ORDER BY rel_type, source, target
            """,
            {"slug": chapter_slug, "plane": CANON_PLANE, "accepted": ACCEPTED},
        )
    ]


def _edge_block(row: dict) -> list[str]:
    """One edge: the claim, then the prose it rests on."""
    flags = []
    if row.get("conflict"):
        flags.append(f"CONFLICTS WITH {row['conflict']}")
    if row.get("status") == CONFLICTED:
        flags.append("LOST TO AN ACCEPTED EDGE")
    if row.get("endpoint_resolved"):
        # The endpoint was chosen to satisfy domain/range, so the check proves nothing.
        flags.append("endpoint chosen by constraint")

    head = f"  {row['source']} -> {row['target']}"
    if row.get("votes"):
        head += f"   [{row['votes']} votes]"
    lines = [head]
    if flags:
        lines.append(f"    !! {'; '.join(flags)}")
    evidence = (row.get("evidence") or "").strip()
    if evidence:
        lines.extend(
            textwrap.wrap(
                evidence, width=WRAP, initial_indent="    ", subsequent_indent="    "
            )
        )
    else:
        # No span means no stated support; say so.
        lines.append("    (no evidence span recorded)")
    if row.get("section_heading"):
        lines.append(f"    from: {row['section_heading']}")
    return lines


def render(chapter_slug: str, rows: list[dict]) -> str:
    """The whole queue as one block of text; pure, so testable without a database."""
    conflicted = [row for row in rows if row.get("conflict")]
    lines = [
        f"REVIEW QUEUE -- {chapter_slug}",
        f"{len(rows)} proposed edge(s) awaiting review, "
        f"{len(conflicted)} in a mutual-exclusion conflict.",
        "Accepted (derived) edges are not listed: they are deterministic.",
        "",
    ]

    if not rows:
        # Printed: an empty queue otherwise looks like a wrong-chapter query.
        lines.append("  nothing proposed for this chapter.")
        return "\n".join(lines)

    if conflicted:
        lines.append("CONTRADICTIONS -- read these first")
        lines.append("-" * WRAP)
        lines.append(
            "  Both halves are in the graph on purpose. Nothing automatic chose between them:"
        )
        lines.append("  there is no oracle, and a silent guess would look exactly like a fact.")
        lines.append("")
        for row in conflicted:
            lines.append(f"  [{row['rel_type']}]")
            lines.extend(_edge_block(row))
            lines.append("")

    by_type: dict[str, list[dict]] = {}
    for row in rows:
        by_type.setdefault(row["rel_type"], []).append(row)

    for rel_type in sorted(by_type):
        group = by_type[rel_type]
        lines.append(f"{rel_type}  ({len(group)})")
        lines.append("-" * WRAP)
        for row in group:
            lines.extend(_edge_block(row))
            lines.append("")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chapter", metavar="SLUG", help="Chapter slug, e.g. the-village-of-barovia")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    with neo4j_session() as session:
        rows = fetch_rows(session, args.chapter)
    print(render(args.chapter, rows))


if __name__ == "__main__":
    main()
