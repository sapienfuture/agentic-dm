"""Score the ANSWER, not the retrieval.

    uv run python -m backend.scripts.eval_answers --dry-run
    uv run python -m backend.scripts.eval_answers
    uv run python -m backend.scripts.eval_answers --model gpt-4o-mini --only a06

Paid: every question is a model call. `--dry-run` shows what would be sent and
spends nothing; a real run prints the running total after every question.

No model grades another: checks are case-insensitive substrings of hand-authored
strings. `refuses` can't be checked that way, so its answers print for a human.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
from pathlib import Path

import yaml

DEFAULT_QUESTIONS = Path("evals/canon-answers.yaml")

#: Phrasings that suggest the model declined. A heuristic: it decides what a human
#: reads (`read it`), never the score.
_REFUSAL_MARKERS = (
    "does not cover",
    "doesn't cover",
    "not covered",
    "did not return",
    "didn't return",
    "does not appear",
    "doesn't appear",
    "no information",
    "not in the canon",
    "canon does not",
    "canon doesn't",
    "nothing in the retrieved",
    "not mentioned",
)

#: A citation as `canon_context` asks the model to write one.
_CITATION = "["

#: The number inside one, so a citation can be checked against what was shown.
_CITATION_NUMBER = re.compile(r"\[(\d+)\]")


def dangling_citations(answer: str, shown: int | None) -> list[int]:
    """Citation numbers the answer used that name no passage it was shown.

    `shown` of `None` means nobody counted, so this says nothing rather than guess.
    """
    if shown is None:
        return []
    used = {int(n) for n in _CITATION_NUMBER.findall(answer)}
    return sorted(n for n in used if n < 1 or n > shown)


def check(question: dict, answer: str, shown: int | None = None) -> dict:
    """What the hand-authored expectations say about one answer. Pure: no model or I/O."""
    lowered = answer.lower()
    missing = [s for s in question.get("must", ()) if s.lower() not in lowered]
    tripped = [s for s in question.get("must_not", ()) if s.lower() in lowered]
    wants_citation = bool(question.get("cites"))
    cited = _CITATION in answer
    dangling = dangling_citations(answer, shown)

    return {
        "id": question["id"],
        "missing": missing,
        "tripped": tripped,
        "uncited": wants_citation and not cited,
        # A citation naming a passage that was never shown is worse than none:
        # it reads to a DM as checkable and is not.
        "dangling": dangling,
        # Reported, never scored. See `_REFUSAL_MARKERS`.
        "refusal_expected": bool(question.get("refuses")),
        "refusal_looks_present": any(m in lowered for m in _REFUSAL_MARKERS),
    }


def verdict(row: dict) -> str:
    """`pass`, `FAIL`, or `read it` for anything a human has to judge."""
    if row["refusal_expected"]:
        return "read it"
    if row["missing"] or row["tripped"] or row["uncited"] or row.get("dangling"):
        return "FAIL"
    return "pass"


def why(row: dict) -> str:
    reasons = []
    if row["missing"]:
        reasons.append(f"missing {row['missing']}")
    if row["tripped"]:
        reasons.append(f"tripwire {row['tripped']}")
    if row["uncited"]:
        reasons.append("no citation")
    if row.get("dangling"):
        reasons.append(f"cites {row['dangling']} of nothing shown")
    if row["refusal_expected"]:
        reasons.append(
            "declined (looks like it)"
            if row["refusal_looks_present"]
            else "DID NOT decline"
        )
    return "; ".join(reasons) or "-"


def compare(before: dict, after: dict) -> str:
    """Two saved runs, and whether the difference is bigger than the noise.

    A two-proportion interval, not a p-value: it says how big the effect could be.
    """
    a_pass, a_n = before["passes"], before["samples"]
    b_pass, b_n = after["passes"], after["samples"]
    a_rate, b_rate = a_pass / max(1, a_n), b_pass / max(1, b_n)
    delta = b_rate - a_rate
    # Standard error of a difference of proportions, then a 95% band.
    spread = 1.96 * math.sqrt(
        a_rate * (1 - a_rate) / max(1, a_n) + b_rate * (1 - b_rate) / max(1, b_n)
    )
    low, high = delta - spread, delta + spread

    lines = [
        f"  before   {a_pass}/{a_n} = {a_rate:.0%}   {before.get('label', '')}",
        f"  after    {b_pass}/{b_n} = {b_rate:.0%}   {after.get('label', '')}",
        "",
        f"  change   {delta:+.0%}   95% CI {low:+.0%} to {high:+.0%}",
    ]
    if low <= 0 <= high:
        lines.append("")
        lines.append("  ZERO IS INSIDE THE INTERVAL. This run does not show a change.")
        lines.append("  It does not show the absence of one either -- a real effect")
        lines.append(f"  smaller than {max(abs(low), abs(high)):.0%} would look exactly like this.")
    else:
        lines.append("")
        lines.append(
            f"  Zero is outside the interval: a {'gain' if delta > 0 else 'loss'} "
            "this run can actually support."
        )

    # Per question, so a moved number can be traced to what moved it.
    lines += ["", f"  {'id':<5} before  after   moved"]
    for qid in sorted(set(before["by_id"]) | set(after["by_id"])):
        was = before["by_id"].get(qid)
        now = after["by_id"].get(qid)
        if was is None or now is None:
            lines.append(f"  {qid:<5} {'--' if was is None else was:<7} "
                         f"{'--' if now is None else now:<7} only in one run")
            continue
        mark = "" if was == now else "  <-"
        lines.append(f"  {qid:<5} {was:<7} {now:<7}{mark}")
    return "\n".join(lines)


def summarise(rows: list[dict], label: str) -> dict:
    """A run, reduced to what `compare` needs. Small enough to commit."""
    by_id: dict[str, list[dict]] = {}
    for row in rows:
        by_id.setdefault(row["id"], []).append(row)
    scored = {k: v for k, v in by_id.items() if not v[0]["refusal_expected"]}
    samples = [r for rs in scored.values() for r in rs]
    return {
        "label": label,
        "samples": len(samples),
        "passes": sum(1 for r in samples if verdict(r) == "pass"),
        "by_id": {
            qid: f"{sum(1 for r in rs if verdict(r) == 'pass')}/{len(rs)}"
            for qid, rs in scored.items()
        },
    }


def wilson(passes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """A 95% Wilson interval for a pass rate: stays in [0, 1] at small n and extreme rates."""
    if total == 0:
        return (0.0, 1.0)
    rate = passes / total
    denominator = 1 + z * z / total
    centre = (rate + z * z / (2 * total)) / denominator
    spread = (
        z
        * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
        / denominator
    )
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def resolvable(total: int, rate: float = 0.8) -> float:
    """Roughly the smallest change in pass rate this many samples can see.

    Half-width of the interval on the difference of two runs (about sqrt(2) times
    one run's), stated for a rate near 0.8. Near 0.5 it is wider.
    """
    if total == 0:
        return 1.0
    low, high = wilson(round(rate * total), total)
    return math.sqrt(2) * (high - low) / 2


def render(rows: list[dict], *, repeat: int = 1) -> str:
    """A pass rate per question, not a verdict: one call is a coin toss."""
    by_id: dict[str, list[dict]] = {}
    for row in rows:
        by_id.setdefault(row["id"], []).append(row)

    out = [f"  {'id':<5} {'passed':<9} why (worst run)", f"  {'-'*5} {'-'*9} {'-'*46}"]
    for qid, runs in by_id.items():
        verdicts = [verdict(r) for r in runs]
        if runs[0]["refusal_expected"]:
            declined = sum(1 for r in runs if r["refusal_looks_present"])
            out.append(f"  {qid:<5} {'read it':<9} declined {declined}/{len(runs)}")
            continue
        passed = sum(1 for v in verdicts if v == "pass")
        worst = next((r for r, v in zip(runs, verdicts) if v != "pass"), runs[0])
        flag = "" if passed in (0, len(runs)) else "   <- INCONSISTENT"
        out.append(f"  {qid:<5} {passed}/{len(runs):<7} {why(worst)}{flag}")

    scored = [rs for rs in by_id.values() if not rs[0]["refusal_expected"]]
    samples = [r for rs in scored for r in rs]
    passes = sum(1 for r in samples if verdict(r) == "pass")
    low, high = wilson(passes, len(samples))
    margin = resolvable(len(samples))

    out.append("")
    # The headline is a rate over every (question, repeat) sample, which carries an
    # interval; "questions that passed every run" only falls as repeats grow.
    out.append(
        f"  pass rate            {passes}/{len(samples)} = {passes / max(1, len(samples)):.0%}"
        f"   95% CI {low:.0%}-{high:.0%}"
    )
    out.append(
        f"  can resolve          a change of about {margin:.0%} or more"
        f"   ({len(samples)} samples)"
    )
    if margin > 0.10:
        # Said out loud so nobody reads a regression the suite can't see.
        out.append(
            "  A SMALLER DIFFERENCE THAN THAT IS NOISE. Raise --repeat, or add"
        )
        out.append("  questions, before believing a change moved this number.")
    always = sum(1 for rs in scored if all(verdict(r) == "pass" for r in rs))
    out.append(f"  passed every run     {always}/{len(scored)}   (a minimum, not a score)")
    out.append(f"  needing a reading    {len(by_id) - len(scored)}")

    # Per book when the suite spans several: a mixed headline compares to neither.
    books = {r.get("book", "cos") for r in samples}
    if len(books) > 1:
        out.append("")
        out.append("  by book")
        for book in sorted(books):
            subset = [r for r in samples if r.get("book", "cos") == book]
            hits = sum(1 for r in subset if verdict(r) == "pass")
            lo, hi = wilson(hits, len(subset))
            out.append(
                f"    {book:8} {hits:3}/{len(subset):<3} = {hits / max(1, len(subset)):.0%}"
                f"   95% CI {lo:.0%}-{hi:.0%}"
            )
    return "\n".join(out)


#: Repeat i uses ANSWER_SEED + i: draws differ within a run but match across runs.
ANSWER_SEED = 20260821


async def _answer(
    question: str, model: str | None, attempt: int = 0,
    only_supported: bool = False, book: str = "cos",
) -> tuple[str, dict | None]:
    """One grounded turn from a FRESH agent.

    Never a shared session: history would leak between questions.
    """
    from backend.agents import canon_context
    from backend.agents.dm_agent import DMAgent
    from backend.campaign.overlay import CampaignRetriever

    # Temperature 0 with a per-repeat seed, so runs compare sample to sample.
    # The book is the question's. No campaign ever: a DM's material must not reach
    # a measurement of the book (`test_the_eval_harnesses_are_campaign_less`).
    agent = DMAgent(
        model=model, temperature=0.0, seed=ANSWER_SEED + attempt,
        depth=canon_context.Depth(only_supported_edges=only_supported),
        canon=CampaignRetriever(None, book=book),
    )
    response = await agent.process_message(
        user_input=question, use_canon=True
    )
    # The passage count travels with the answer so citations can be checked.
    return response.message, response.cost, len(response.sources or ())


def spend_of(cost: dict | None) -> float | None:
    """Dollars for one call, or `None` when nobody can say.

    `usd` is `None` for a model `pricing.estimate` does not list; never coerce it to 0.
    """
    if not cost:
        return None
    return cost.get("usd")


#: Calls in flight. Each sample has its own agent, so the cap is the rate limit only.
CONCURRENCY = 8


async def run(
    questions: list[dict], model: str | None, *, show: bool, repeat: int = 1,
    only_supported: bool = False,
) -> list[dict]:
    semaphore = asyncio.Semaphore(CONCURRENCY)
    done = 0
    total = len(questions) * repeat

    async def one(question: dict, attempt: int) -> dict:
        nonlocal done
        async with semaphore:
            answer, cost, shown = await _answer(
                question["question"], model, attempt, only_supported,
                question.get("book", "cos"),
            )
        row = check(question, answer, shown)
        row["answer"] = answer
        row["attempt"] = attempt
        row["book"] = question.get("book", "cos")
        row["usd"] = spend_of(cost)
        done += 1
        print(f"  [{done}/{total}] {row['id']:<5} {verdict(row)}")
        return row

    # Gathered, so results come back in a fixed order however they finished.
    rows = list(
        await asyncio.gather(
            *(one(q, a) for a in range(1, repeat + 1) for q in questions)
        )
    )

    spent = sum(r["usd"] for r in rows if r["usd"] is not None)
    unpriced = sum(1 for r in rows if r["usd"] is None)
    for row in rows:
        if show or row["refusal_expected"] or verdict(row) == "FAIL":
            print(f"\n  {row['id']} ({row['attempt']}) {verdict(row)}")
            print(f"        {row['answer'].strip()[:600]}")
    print(f"\n  total spent          ${spent:.4f}")
    if unpriced:
        # Never folded in as zero, or "$0.0000" reads as free.
        print(f"  calls with no rate   {unpriced} of {len(questions)} — total is a FLOOR")
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--model", default=None, help="defaults to the configured one")
    parser.add_argument("--only", nargs="*", help="question ids to run")
    parser.add_argument("--show", action="store_true", help="print every answer")
    parser.add_argument(
        "--repeat", type=int, default=3,
        help="runs per question. 1 reports a coin toss as a fact; "
             "45 samples resolve about 16 points, 200 about 8",
    )
    parser.add_argument(
        "--save", type=Path, help="write this run's summary, for --compare"
    )
    parser.add_argument("--label", default="", help="what this run is testing")
    parser.add_argument(
        "--only-supported-edges", action="store_true",
        help="withhold a guessed edge whose cited sentence does not support it",
    )
    parser.add_argument(
        "--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"),
        help="two saved runs: is the difference bigger than the noise? "
             "Spends nothing.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print what would be asked and spend nothing",
    )
    args = parser.parse_args()

    if args.compare:
        before, after = (json.loads(path.read_text()) for path in args.compare)
        print(compare(before, after))
        return 0

    questions = yaml.safe_load(args.questions.read_text())["questions"]
    if args.only:
        questions = [q for q in questions if q["id"] in set(args.only)]

    if args.dry_run:
        print(f"{len(questions)} questions, no model call, nothing spent\n")
        for q in questions:
            print(f"  {q['id']:<5} {q['question']}")
            for field in ("must", "must_not"):
                if q.get(field):
                    print(f"        {field:<9} {q[field]}")
            for flag in ("cites", "refuses"):
                if q.get(flag):
                    print(f"        {flag:<9} required")
        return 0

    rows = asyncio.run(
        run(questions, args.model, show=args.show, repeat=args.repeat,
            only_supported=args.only_supported_edges)
    )
    print()
    print(render(rows, repeat=args.repeat))
    if args.save:
        args.save.write_text(json.dumps(summarise(rows, args.label), indent=2))
        print(f"\n  saved to {args.save}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
