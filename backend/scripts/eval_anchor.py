"""Score where a generated scene would be filed, against hand-authored cases.

    uv run python -m backend.scripts.eval_anchor
    uv run python -m backend.scripts.eval_anchor --verbose
    uv run python -m backend.scripts.eval_anchor --save evals/baselines/x.json
    uv run python -m backend.scripts.eval_anchor --compare before.json after.json
    uv run python -m backend.scripts.eval_anchor --model gpt-4o-mini   # SPENDS

Free by default (`suggest_anchor` is deterministic). `--model` scores the
model rule `place_it` and SPENDS. Ten cases, no interval: a two-case difference
is not a result. Any accepted id counts; misses print with their `why`.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

DEFAULT_CASES = Path("evals/anchor-cases.yaml")


def score(case: dict, suggested: str, chapters: tuple[str, ...]) -> dict:
    """One case's outcome. Pure, so it can be tested against strings."""
    accept = list(case.get("accept") or ())
    hit = suggested in accept
    wanted_chapters = {a.split("#")[0] for a in accept}
    return {
        "id": case["id"],
        "subject": case.get("subject", ""),
        "why": case.get("why", ""),
        "accept": accept,
        "suggested": suggested,
        "hit": hit,
        # Right chapter, wrong beat (ranking) vs another adventure (anthology rule).
        "right_chapter": bool(suggested) and suggested.split("#")[0] in wanted_chapters,
        "chapters": list(chapters),
    }


def summarize(rows: list[dict]) -> dict:
    total = len(rows)
    hits = [r for r in rows if r["hit"]]
    near = [r for r in rows if not r["hit"] and r["right_chapter"]]
    return {
        "cases": total,
        "hits": len(hits),
        "rate": len(hits) / total if total else 0.0,
        # Counted apart, never folded into the rate: a near miss is still a miss.
        "right_chapter_wrong_beat": len(near),
        "elsewhere": total - len(hits) - len(near),
        "missed": [r["id"] for r in rows if not r["hit"]],
    }


def render(rows: list[dict], found: dict, verbose: bool = False) -> str:
    lines = [
        f"  {found['hits']}/{found['cases']} anchored where a DM would put it "
        f"({found['rate']:.0%})",
        f"  {found['right_chapter_wrong_beat']} in the right chapter, wrong beat",
        f"  {found['elsewhere']} somewhere else entirely",
    ]
    misses = [r for r in rows if not r["hit"]]
    if misses:
        lines.append("")
        for row in misses:
            where = "right chapter" if row["right_chapter"] else "ANOTHER CHAPTER"
            lines.append(f"    {row['id']}  {row['subject']!r}")
            lines.append(f"      wanted {row['accept']} -- {row['why']}")
            lines.append(f"      got    {row['suggested'] or '(nothing)'}  [{where}]")
    if verbose:
        lines.append("")
        for row in rows:
            if row["hit"]:
                lines.append(f"    {row['id']}  ok  {row['suggested']}")
    return "\n".join(lines)


def _save(path: Path, label: str, rows: list[dict], found: dict) -> None:
    """Case ids and outcomes only -- no prose, so this can be committed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "label": label,
        **{k: v for k, v in found.items() if k != "missed"},
        "outcomes": {
            r["id"]: ("hit" if r["hit"]
                      else "near" if r["right_chapter"] else "elsewhere")
            for r in rows
        },
    }, indent=1, sort_keys=True) + "\n")


def _compare(before: Path, after: Path) -> int:
    """What moved, by case. Exact: nothing here runs a model."""
    a = json.loads(before.read_text())
    b = json.loads(after.read_text())
    print(f"  {a['hits']}/{a['cases']} -> {b['hits']}/{b['cases']}")
    moved = {
        cid: (a["outcomes"].get(cid, "absent"), b["outcomes"].get(cid, "absent"))
        for cid in sorted(set(a["outcomes"]) | set(b["outcomes"]))
        if a["outcomes"].get(cid) != b["outcomes"].get(cid)
    }
    if not moved:
        print("  no case changed outcome. Deterministic, so this is identical "
              "rather than indistinguishable.")
        return 0
    for cid, (was, now) in moved.items():
        print(f"    {cid:5} {was} -> {now}")
    return 0


def _with_model(cases, retrievers, model: str) -> list[dict]:
    """The same cases, scored through `place_it`, sequentially on purpose."""
    import asyncio

    from openai import AsyncOpenAI

    from backend.agents.canon_context import place_it, sources, suggest_anchor
    from backend.canon.retrieval import CanonRetriever  # noqa: F401
    from backend.core.config import settings

    client = AsyncOpenAI(api_key=settings.openai_api_key)

    async def one(case):
        retrieval = retrievers[case.get("book", "cos")].retrieve(case["subject"])
        chosen = await place_it(
            client, subject=case["subject"], body="",
            shown=sources(retrieval), model=model,
        )
        # Fall back to the deterministic guess on "", as the app does.
        deterministic, chapters = suggest_anchor(retrieval)
        return score(case, chosen or deterministic, chapters)

    async def run():
        return [await one(case) for case in cases]

    return asyncio.run(run())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--verbose", action="store_true",
                        help="print the cases that passed as well")
    parser.add_argument("--save", type=Path, metavar="PATH")
    parser.add_argument("--label", default="")
    parser.add_argument("--compare", nargs=2, type=Path,
                        metavar=("BEFORE", "AFTER"))
    parser.add_argument(
        "--model", default="",
        help="also score `place_it` with this model. SPENDS: one cheap call "
             "per case.",
    )
    args = parser.parse_args()

    if args.compare:
        return _compare(*args.compare)

    from backend.agents.canon_context import suggest_anchor
    from backend.canon.retrieval import CanonRetriever

    cases = yaml.safe_load(args.cases.read_text())["cases"]
    # One retriever per book, chosen by the case, not a flag.
    retrievers: dict[str, CanonRetriever] = {}
    rows = []
    for case in cases:
        book = case.get("book", "cos")
        if book not in retrievers:
            retrievers[book] = CanonRetriever(book=book)
        retrieval = retrievers[book].retrieve(case["subject"])
        suggested, chapters = suggest_anchor(retrieval)
        rows.append(score(case, suggested, chapters))

    found = summarize(rows)
    placed_rows = _with_model(cases, retrievers, args.model) if args.model else []
    print(f"anchor suggestions over {len(cases)} hand-authored cases")
    print()
    print(render(rows, found, verbose=args.verbose))
    if placed_rows:
        placed = summarize(placed_rows)
        print()
        print(f"  with `place_it` ({args.model}), on the same cases:")
        print(render(placed_rows, placed, verbose=args.verbose))
        print()
        moved = [
            (a["id"], a["hit"], b["hit"])
            for a, b in zip(rows, placed_rows) if a["hit"] != b["hit"]
        ]
        print(f"  {found['hits']}/{found['cases']} -> "
              f"{placed['hits']}/{placed['cases']}")
        for cid, was, now in moved:
            print(f"    {cid:5} {'hit' if was else 'miss'} -> "
                  f"{'hit' if now else 'miss'}")
    if args.save:
        # Record the model run when there is one: it is what the app files by.
        keep = placed_rows or rows
        _save(args.save, args.label, keep, summarize(keep))
        print(f"\n  saved to {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
