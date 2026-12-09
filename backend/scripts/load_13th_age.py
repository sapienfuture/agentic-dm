#!/usr/bin/env python3
"""Load Seth's 13th Age 2e books (Heroes' Handbook, Gamemaster's Guide) as rules.

    uv run python -m backend.scripts.load_13th_age [--apply] [--dir data/books/13th-age-2e]

The PDFs are private drafts: they stay under gitignored data/ and are stored with
`reference` false, so only their owner's searches read them. No model runs; a re-run
replaces only each book's own prefix. Embeddings follow the settings switch.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.scripts.load_srd import load
from backend.system.thirteenth_age import RULE_DOCUMENTS, edition_label

DEFAULT_DIR = Path("data/books/13th-age-2e")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR,
                        help="where the two PDFs are, by the names in thirteenth_age.py")
    parser.add_argument("--apply", action="store_true",
                        help="write them; without this nothing is stored")
    args = parser.parse_args()

    missing = [args.dir / d.filename for d in RULE_DOCUMENTS.values()
               if not (args.dir / d.filename).exists()]
    if missing:
        print("no such file: " + ", ".join(str(m) for m in missing), file=sys.stderr)
        return 1
    for doc in RULE_DOCUMENTS.values():
        totals = load(args.dir / doc.filename, doc, apply=args.apply)
        print(f"{doc.title} ({edition_label(doc.edition)})")
        for key in sorted(totals):
            print(f"  {key:22} {totals[key]}")
    print("\nwritten, not public" if args.apply else "\nnothing written -- pass --apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
