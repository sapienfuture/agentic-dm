"""Record a human's decision on proposed canon.

    uv run python -m backend.scripts.accept_edges the-village-of-barovia \
        --accept "Mirabel|OWNS|Blood of the Vine Tavern"            # report
    uv run python -m backend.scripts.accept_edges the-village-of-barovia --reject "..." --apply

The other half of `review_queue.py`: a person read the edge against the book and
found it true (votes measure agreement, not truth). Both decisions are stamped and
kept, since "examined and refused" beats absence.
"""

from __future__ import annotations

import os
from datetime import date

from backend.canon.ids import CANON_PLANE
from backend.scripts._common import add_write_mode, neo4j_session, script_parser

ACCEPTED = "accepted"
REJECTED = "rejected"

#: Matched on names (what the queue prints), scoped to the chapter.
MATCH_EDGE = """
MATCH (a:Entity {plane:$plane})-[r]->(b:Entity {plane:$plane})
WHERE a.name = $source AND b.name = $target AND type(r) = $rel_type
  AND r.chapter_slug = $slug
"""
SET_STATUS = MATCH_EDGE + """
SET r.status = $status, r.reviewed_by = $who, r.reviewed_at = $when
RETURN count(r) AS c
"""
COUNT = MATCH_EDGE + "RETURN count(r) AS c"


def parse_spec(spec: str) -> tuple[str, str, str]:
    """`Source|REL_TYPE|Target`.

    Pipes, because names contain spaces, commas and colons; no pipe is in the corpus.
    """
    parts = [part.strip() for part in spec.split("|")]
    if len(parts) != 3 or not all(parts):
        raise ValueError(
            f"expected 'Source|REL_TYPE|Target', got {spec!r}"
        )
    return parts[0], parts[1], parts[2]


def set_status(session, slug: str, spec: str, status: str, who: str, *, apply: bool) -> int:
    source, rel_type, target = parse_spec(spec)
    return session.run(
        SET_STATUS if apply else COUNT,
        {
            "plane": CANON_PLANE,
            "slug": slug,
            "source": source,
            "target": target,
            "rel_type": rel_type,
            "status": status,
            "who": who,
            "when": date.today().isoformat(),
        },
    ).single()["c"]


def main(argv: list[str] | None = None) -> int:
    parser = script_parser(__doc__)
    parser.add_argument("chapter", metavar="SLUG")
    parser.add_argument("--accept", action="append", default=[], metavar="SPEC")
    parser.add_argument("--reject", action="append", default=[], metavar="SPEC")
    parser.add_argument(
        "--by",
        default=os.getenv("USER", "unknown"),
        help="Who reviewed it. Recorded on the edge.",
    )
    add_write_mode(parser, "Record the decisions")
    args = parser.parse_args(argv)

    if not args.accept and not args.reject:
        parser.error("nothing to do: pass --accept or --reject")

    missed = 0
    with neo4j_session() as session:
        for status, specs in ((ACCEPTED, args.accept), (REJECTED, args.reject)):
            verb = status if args.apply else f"would {status[:-2]}"
            for spec in specs:
                changed = set_status(session, args.chapter, spec, status, args.by,
                                     apply=args.apply)
                mark = "ok" if changed else "NO MATCH"
                print(f"  {verb:<14} {spec}  [{mark}]")
                missed += not changed
    if not args.apply:
        print("  report only; pass --apply to record")
    return 1 if missed else 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
