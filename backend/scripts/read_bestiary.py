"""Read the 13th Age 2e bestiary from the GM's Guide PDF into the local monster cache.

    uv run python -m backend.scripts.read_bestiary /path/to/GMs-Guide.pdf

Free and local: no model, no network. It reads the chapter's two-column pages with
pymupdf (columns are split by position, not by `pdftotext -layout`), builds each stat
block in the shape of `backend/system/thirteenth_age_monsters.Monster`, and writes the
gitignored cache `data/13th-age-2e/monsters.json`. Then it prints a coverage report:
stat blocks found, read cleanly, within the chapter's Baseline Stats tables, and the
monsters it could not read, by name, to type in by hand.

Book text only ever goes to the cache under `data/`; the report prints names and numbers.
The PDF is never copied into the repo.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pymupdf

from backend.system.thirteenth_age_bestiary_baseline import check_baseline, read_baselines
from backend.system.thirteenth_age_bestiary_blocks import read_monsters
from backend.system.thirteenth_age_bestiary_by_hand import load_by_hand, merge, template

_DATA = Path(__file__).resolve().parents[2] / "data" / "13th-age-2e"
CACHE_PATH = _DATA / "monsters.json"
BY_HAND_PATH = _DATA / "monsters-by-hand.json"  # typed by Seth; the reader only reads it

# --- report ----------------------------------------------------------------------------------


def chapter_pages(doc: pymupdf.Document) -> range:
    """The pages of the Monsters chapter: those whose running head says so, first to last."""
    hits = [i for i, p in enumerate(doc) if "GAMEMASTER'S GUIDE: MONSTERS" in p.get_text()[:200]]
    if not hits:
        raise SystemExit(
            "no page with the running head GAMEMASTER'S GUIDE: MONSTERS; is this the GM's Guide?"
        )
    return range(hits[0], hits[-1] + 1)


def run(
    pdf: Path,
    out: Path = CACHE_PATH,
    pages: range | None = None,
    by_hand: Path = BY_HAND_PATH,
) -> dict[str, Any]:
    typed = load_by_hand(by_hand)  # before anything is written: a bad entry leaves the cache alone
    typed_names = {m.name for m in typed}
    doc = pymupdf.open(pdf)
    pages = pages or chapter_pages(doc)
    table = read_baselines(doc)
    reads = read_monsters(doc, pages)
    for r in reads:
        if r.monster is not None:
            r.deviations = check_baseline(r.monster, table) or []
            r.within = None if check_baseline(r.monster, table) is None else not r.deviations
    initiative_lines = sum(doc[i].get_text().count("Initiative:") for i in pages)
    per_page: dict[int, int] = {}
    for r in reads:
        per_page[r.page] = per_page.get(r.page, 0) + 1
    unmatched = [
        i + 1 for i in pages if doc[i].get_text().count("Initiative:") != per_page.get(i, 0)
    ]
    read_ok = [r for r in reads if r.monster is not None]
    within = [r for r in read_ok if r.within]
    outside = [r for r in read_ok if r.within is False]
    unchecked = [r for r in read_ok if r.within is None]
    misses = [r for r in reads if r.monster is None and r.name not in typed_names]
    check = [(r.name, "; ".join(r.deviations)) for r in outside if r.name not in typed_names]
    monsters = merge([r.monster for r in read_ok if r.monster], typed)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "monsters": [m.to_dict() for m in monsters],
                "needs_check": [{"name": n, "why": why} for n, why in check],
                "misses": [{"name": r.name, "page": r.page + 1, "why": r.problems} for r in misses],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {
        "initiative_lines": initiative_lines,
        "pages_where_counts_differ": unmatched,
        "found": len(reads),
        "read": len(read_ok),
        "within": len(within),
        "outside": [(r.name, r.deviations) for r in outside],
        "unchecked": [r.name for r in unchecked],
        "misses": [(r.name, r.page + 1, r.problems) for r in misses],
        "typed_by_hand": len(typed),
        "wrote": str(out),
    }


def print_report(rep: dict[str, Any]) -> None:
    found, read, within = rep["found"], rep["read"], rep["within"]
    pct = (lambda n: f"{100 * n / found:.0f}%") if found else (lambda n: "-")
    print(f"Initiative lines in the chapter: {rep['initiative_lines']}")
    print(f"Stat blocks found:               {found}")
    if rep["pages_where_counts_differ"]:
        print(
            "  pdf pages whose 'Initiative:' count differs from blocks read: "
            f"{rep['pages_where_counts_differ']}"
        )
    print(f"Read cleanly:                    {read} ({pct(read)})")
    print(f"  within the baseline table:     {within} ({pct(within)})")
    print(f"  outside the baseline table:    {len(rep['outside'])} (check by hand)")
    print(f"  no baseline row for the level: {len(rep['unchecked'])}")
    print(f"Typed by hand:                   {rep['typed_by_hand']} (from {BY_HAND_PATH.name})")
    print(f"Misses, to type in by hand:      {len(rep['misses'])}")
    for name, page, problems in rep["misses"]:
        print(f"  MISS    {name} (pdf page {page}): {', '.join(problems)}")
    for name, dev in rep["outside"]:
        print(f"  OUTSIDE {name}: {'; '.join(dev)}")
    for name in rep["unchecked"]:
        print(f"  NO ROW  {name}")
    print(f"Cache written to {rep['wrote']} (gitignored; never commit it).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "pdf",
        type=Path,
        nargs="?",
        help="The GM's Guide 05-22 draft PDF (kept outside the repo).",
    )
    parser.add_argument("--out", type=Path, default=CACHE_PATH, help="Where to write the cache.")
    parser.add_argument(
        "--by-hand", type=Path, default=BY_HAND_PATH, help="The file of hand-typed monsters."
    )
    parser.add_argument(
        "--template",
        action="store_true",
        help="Print a blank monster to copy into the by-hand file, then stop.",
    )
    args = parser.parse_args(argv)
    if args.template:
        print(json.dumps(template(), indent=2))
        return 0
    if args.pdf is None or not args.pdf.is_file():
        print(f"no such file: {args.pdf}", file=sys.stderr)
        return 2
    try:
        report = run(args.pdf, args.out, by_hand=args.by_hand)
    except ValueError as err:  # a bad by-hand file: nothing was written
        print(err, file=sys.stderr)
        return 2
    print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
