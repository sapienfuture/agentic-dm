"""Extract, write and verify every chapter, in the book's own order.

    uv run python -m backend.scripts.build_book --dry-run
    uv run python -m backend.scripts.build_book --max-spend 2.50

PAID RUN: extraction spends; `--dry-run` first, and spend is capped (gate G5).
One chapter at a time, never in parallel, so no chapter is half-written. A
verifier failure halts the run (gate G2), it does not skip. Cost is estimated
from each artifact's `run.total_calls`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path

CANDIDATES = Path("data/canon/candidates")
RUNS = Path("data/canon/runs")
LOG = Path("data/canon/build-book.jsonl")

#: From chapter 3's artifact (270 calls, about $0.05); an estimate.
USD_PER_CALL = 0.05 / 270

#: The knowledge skill's vote settings, passed explicitly so they're visible.
SAMPLES, NODE_K, EDGE_K = "5", "1", "3"

#: In-flight extraction calls. SDK backoff is raised to match: an exhausted
#: retry drops a whole sample from the vote and fails the chapter.
CONCURRENCY = "40"


def chapters() -> list[tuple[str, str]]:
    """(title, slug) in the book's own order."""
    from backend.scripts.extract_canon import load_chapters

    return [(c.title, c.slug) for c in load_chapters("ddb")]


def run(cmd: list[str]) -> tuple[int, str]:
    result = subprocess.run(cmd, capture_output=True, text=True)
    return result.returncode, (result.stdout or "") + (result.stderr or "")


def spend_of(slug: str) -> tuple[int, float]:
    """Calls and estimated dollars, from the run artifact the write left."""
    path = RUNS / f"{slug}.json"
    if not path.exists():
        return 0, 0.0
    calls = int(json.loads(path.read_text()).get("run", {}).get("total_calls", 0) or 0)
    return calls, calls * USD_PER_CALL


def note(record: dict) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as handle:
        handle.write(json.dumps(record) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", action="append", default=[], metavar="SLUG",
                        help="Build just these chapters. Repeatable.")
    parser.add_argument("--start-at", metavar="SLUG",
                        help="Resume from this chapter, skipping earlier ones.")
    # Skip chapters already built at these settings, wherever they sit.
    parser.add_argument("--skip", action="append", default=[], metavar="SLUG",
                        help="Leave these chapters alone. Repeatable.")
    parser.add_argument("--max-spend", type=float, default=2.50,
                        help="Halt before a chapter that would cross this. G5's trigger.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the plan and spend nothing.")
    args = parser.parse_args()

    plan = chapters()
    if args.only:
        plan = [c for c in plan if c[1] in args.only]
    if args.skip:
        plan = [c for c in plan if c[1] not in args.skip]
    if args.start_at:
        slugs = [s for _, s in plan]
        if args.start_at not in slugs:
            parser.error(f"--start-at {args.start_at!r} is not a chapter slug")
        plan = plan[slugs.index(args.start_at):]

    print(f"  {len(plan)} chapters, cap ${args.max_spend:.2f}\n")
    if args.dry_run:
        for title, slug in plan:
            print(f"    {slug:<34} {title}")
        return 0

    CANDIDATES.mkdir(parents=True, exist_ok=True)
    spent = 0.0
    started = time.time()

    for index, (title, slug) in enumerate(plan, start=1):
        if spent >= args.max_spend:
            print(f"\n  HALT: spend ${spent:.2f} reached the cap before {slug}.")
            print("  Gate G5. Raise --max-spend and use --start-at to continue.")
            return 2

        print(f"  [{index}/{len(plan)}] {slug}")
        artifact = CANDIDATES / f"{slug}.json"

        code, output = run([
            "uv", "run", "python", "-m", "backend.scripts.extract_canon", title,
            "--samples", SAMPLES, "--node-k", NODE_K, "--edge-k", EDGE_K,
            "--concurrency", CONCURRENCY, "-o", str(artifact),
        ])
        if code != 0:
            print(f"      EXTRACT FAILED\n{output[-1500:]}")
            note({"slug": slug, "stage": "extract", "ok": False, "output": output[-2000:]})
            return 1

        # `--replace` everywhere: the whole book is built the same way.
        code, output = run([
            "uv", "run", "python", "-m", "backend.scripts.write_canon", str(artifact),
            "--chapter", slug, "--replace",
        ])
        if code != 0:
            # An empty chapter (e.g. Appendix A) is refused by the writer but is
            # not a pipeline fault.
            if "no node survived the filters" in output:
                calls, usd = spend_of(slug)
                spent += usd
                print(f"      EMPTY  nothing in-world; skipped  (cumulative ${spent:.2f})")
                note({"slug": slug, "stage": "write", "ok": True, "empty": True,
                      "usd": round(usd, 4), "cumulative_usd": round(spent, 4)})
                continue
            print(f"      WRITE FAILED\n{output[-1500:]}")
            note({"slug": slug, "stage": "write", "ok": False, "output": output[-2000:]})
            return 1

        verifier = Path.home() / ".claude/skills/canon-to-neo4j/verifier.sh"
        code, output = run([str(verifier), slug])
        calls, usd = spend_of(slug)
        spent += usd
        ok = code == 0
        note({
            "slug": slug, "stage": "verify", "ok": ok, "calls": calls,
            "usd": round(usd, 4), "cumulative_usd": round(spent, 4),
            "output": output[-2000:],
        })
        status = "PASS" if ok else "FAIL"
        print(f"      {status}  {calls} calls  ~${usd:.3f}  (cumulative ${spent:.2f})")
        if not ok:
            # Gate G2: halt on a verifier anomaly, do not retry, do not carry on.
            print(f"\n  HALT: verifier failed on {slug}. Gate G2.\n{output[-1200:]}")
            return 1

    minutes = (time.time() - started) / 60
    print(f"\n  {len(plan)} chapters built, ~${spent:.2f}, {minutes:.0f} min")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
