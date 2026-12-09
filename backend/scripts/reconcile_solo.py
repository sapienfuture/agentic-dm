"""Check a solo session's log against what the GM said: rolls, in-play numbers, conditions.

    uv run python -m backend.scripts.reconcile_solo --campaign my-table [--session ID]

Reads only. Prints one line per mismatch, `seq N: kind: what`, then a count. Exits 0 when
the session reconciles and 1 when it doesn't. Without `--session` it checks the table's
latest solo session. The check itself is `backend/campaign/solo_reconcile.py`.
"""

from __future__ import annotations

import sys

from backend.campaign import solo_reconcile
from backend.scripts._common import read_only_session, script_parser

LATEST = """
MATCH (s:SoloSession {campaign:$slug}) RETURN s.id AS id ORDER BY s.number DESC LIMIT 1
"""


def latest_session(slug: str) -> str | None:
    with read_only_session() as session:
        row = session.run(LATEST, {"slug": slug}).single()
    return row["id"] if row else None


def check(session_id: str) -> list[solo_reconcile.Mismatch]:
    with read_only_session() as session:
        return solo_reconcile.reconcile(session, session_id=session_id)


def main(argv: list[str] | None = None) -> int:
    parser = script_parser(__doc__)
    parser.add_argument("--campaign", required=True, help="The table's slug.")
    parser.add_argument("--session", default="", help="A solo session id; default: the latest.")
    args = parser.parse_args(argv)
    session_id = args.session or latest_session(args.campaign)
    if not session_id:
        print(f"no solo session at table {args.campaign!r}", file=sys.stderr)
        return 2
    try:
        found = check(session_id)
    except LookupError as missing:
        print(str(missing).strip("'\""), file=sys.stderr)
        return 2
    for mismatch in found:
        print(mismatch.line())
    print(f"{len(found)} mismatch(es) in {session_id}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
