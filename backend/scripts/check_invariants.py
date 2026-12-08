"""Check the things that must be true of the graph.

    uv run python -m backend.scripts.check_invariants

Read-only, so safe mid-session; exits non-zero on a violation so it can gate.
The rules live in `backend/campaign/invariants.py`; this only prints them.
"""

from __future__ import annotations

import argparse
import sys

from backend.campaign import invariants
from backend.core.database import read_only_session


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Print only what is broken. Exit code says the rest.",
    )
    args = parser.parse_args()

    with read_only_session() as session:
        found = invariants.run(session)

    broken = 0
    for check, rows in found:
        if not rows:
            if not args.quiet:
                print(f"  ok      {check.name}")
            continue
        broken += 1
        # Queries are capped at `ROW_LIMIT`: a full page means "at least".
        capped = "at least " if len(rows) >= invariants.ROW_LIMIT else ""
        print(f"  BROKEN  {check.name} -- {capped}{len(rows)} row(s)")
        # A handful of example rows, not all.
        for row in rows[:5]:
            campaign = row.get("campaign") or "-"
            print(f"            {campaign}  {row.get('id')}  ({row.get('why')})")
        if len(rows) > 5:
            print(f"            ... and {len(rows) - 5} more")
        print(f"            fix: {check.fix}")

    if broken:
        print(f"\n{broken} of {len(found)} invariants broken")
        return 1
    print(f"\nall {len(found)} invariants hold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
