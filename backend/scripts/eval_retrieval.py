"""Score canon retrieval against the hand-authored question set.

    uv run python -m backend.scripts.eval_retrieval
    uv run python -m backend.scripts.eval_retrieval --limit 3 --verbose
    uv run python -m backend.scripts.eval_retrieval --save evals/baselines/x.json
    uv run python -m backend.scripts.eval_retrieval --compare before.json after.json
    uv run python -m backend.scripts.eval_retrieval --system 13th-age-2e
    uv run python -m backend.scripts.eval_retrieval --searches evals/rule-searches/srd-B.yaml

Free and deterministic (no model runs), so `--compare` lists the questions
that changed rather than an interval. Gold is section ids. `no-anchor` (needs
an alias or entity) is reported apart from `missed` (a ranking problem).
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import yaml

from backend.canon.retrieval import DEFAULT_LIMIT, CanonRetriever, Retrieval

DEFAULT_QUESTIONS = Path("evals/canon-questions.yaml")


def reciprocal_rank(retrieved: tuple[str, ...], gold: list[str]) -> float:
    """1/rank of the first gold section among those returned (budget included), or 0."""
    for position, section_id in enumerate(retrieved, start=1):
        if section_id in gold:
            return 1.0 / position
    return 0.0


def hit_path(result: Retrieval, gold: list[str]) -> str:
    """Which path produced the FIRST gold passage, or empty if none did.

    Not `result.path`: name-anchored results also carry text passages, so credit
    follows the passage.
    """
    for passage in result.passages:
        if passage.section_id in gold:
            return passage.path
    return ""


def score(question: dict, result: Retrieval) -> dict:
    gold = list(question.get("sections") or [])
    retrieved = result.section_ids
    # No gold means the books cannot answer it: right only when nothing comes back.
    hit = any(section_id in gold for section_id in retrieved) if gold else not retrieved
    if gold:
        first_hit = bool(retrieved) and retrieved[0] in gold
        top3 = any(section_id in gold for section_id in retrieved[:3])
    else:
        # A question the book cannot answer: right only when nothing comes back.
        first_hit = top3 = not retrieved
    return {
        "first_hit": first_hit,
        "top3": top3,
        "hit_path": hit_path(result, gold),
        # The author's prediction of the answering path, made before any run.
        # Never backfilled: a label chosen after seeing the result can't be wrong.
        "needs": question.get("needs", ""),
        "id": question["id"],
        "question": question["question"],
        "gold": gold,
        "retrieved": list(retrieved),
        "anchored": bool(result.anchors),
        "anchors": [f"{a.surface}->{a.name}" for a in result.anchors],
        "hit": hit,
        "rr": reciprocal_rank(retrieved, gold),
        "dropped": result.dropped,
        "ambiguous": list(result.ambiguous),
        "miss_reason": result.miss_reason,
        "path": result.path or "-",
        "terms": list(result.terms),
    }


def summarize(rows: list[dict]) -> dict:
    """Headline figures over the ANSWERABLE questions (those with gold sections).

    A question with no gold is not in the books; the lookup always returns
    something, so counting it as a miss capped every score. Those rows get their
    own `no_answer` figure: how many came back empty, by id.
    """
    total = len(rows)
    answerable_rows = [r for r in rows if r.get("gold")]
    none_rows = [r for r in rows if not r.get("gold")]
    answerable = len(answerable_rows)
    anchored = [r for r in answerable_rows if r["anchored"]]
    hits = [r for r in answerable_rows if r["hit"]]
    rows_all = rows
    rows = answerable_rows
    return {
        "total": total,
        "answerable": answerable,
        "no_answer": {
            "n": len(none_rows),
            "empty": sum(1 for r in none_rows if not r.get("retrieved")),
            "empty_ids": [r["id"] for r in none_rows if not r.get("retrieved")],
            "returned_ids": [r["id"] for r in none_rows if r.get("retrieved")],
        },
        "anchored": len(anchored),
        "hits": len(hits),
        # Recall over anchored questions only, beside overall recall.
        "recall_overall": len(hits) / answerable if answerable else 0.0,
        # Hits among the anchored, not all hits: text fallback answers unanchored ones.
        "recall_anchored": (
            sum(1 for r in anchored if r["hit"]) / len(anchored) if anchored else 0.0
        ),
        "mrr": sum(r["rr"] for r in rows) / answerable if answerable else 0.0,
        # The rules eval's headline: the FIRST passage shown is the right one.
        "first_hit": (
            sum(1 for r in rows if r.get("first_hit")) / answerable if answerable else 0.0),
        "top3": sum(1 for r in rows if r.get("top3")) / answerable if answerable else 0.0,
        "no_anchor": [r["id"] for r in rows if not r["anchored"]],
        "anchored_but_missed": [r["id"] for r in rows if r["anchored"] and not r["hit"]],
        # Wall time per lookup. The median is the typical wait, the slowest the worst.
        "median_seconds": (
            statistics.median(r["seconds"] for r in rows_all if "seconds" in r)
            if any("seconds" in r for r in rows_all) else 0.0
        ),
        "slowest_seconds": max((r["seconds"] for r in rows_all if "seconds" in r), default=0.0),
        # How the question anchored, not which path answered.
        "by_path": {
            path: {
                "n": len(group),
                "hits": sum(1 for r in group if r["hit"]),
            }
            for path in ("graph", "text", "fused", "-")
            if (group := [r for r in rows if r["path"] == path])
        },
        # Answering path, never merged, so the text fallback can't pass as a graph win.
        "by_answer": {
            path: n
            for path in ("graph", "text", "fused")
            if (n := sum(1 for r in rows if r["hit_path"] == path)) or path != "fused"
        },
        # Prediction (`needs: graph|text`) against outcome; disagreements are listed.
        "by_needs": {
            needs: {
                "n": len(group),
                "hits": sum(1 for r in group if r["hit"]),
                "answered_by_graph": sum(1 for r in group if r["hit_path"] == "graph"),
                "answered_by_text": sum(
                    1 for r in group if r["hit_path"] in ("text", "fused")
                ),
                "anchored": sum(1 for r in group if r["anchored"]),
            }
            for needs in ("graph", "text", "either")
            if (group := [r for r in rows if r["needs"] == needs])
        },
    }


def render(rows: list[dict], summary: dict, *, verbose: bool) -> str:
    out: list[str] = []
    out.append(f"  {'id':<5} {'path':<6} {'hit':<5} {'rr':<5} question")
    out.append(f"  {'-'*5} {'-'*6} {'-'*5} {'-'*5} {'-'*44}")
    for row in rows:
        out.append(
            f"  {row['id']:<5} {row['path']:<6} "
            f"{'yes' if row['hit'] else 'NO':<5} {row['rr']:<5.2f} {row['question'][:44]}"
        )

    out.append("")
    out.append("  questions, by how they anchored")
    for path, stat in summary["by_path"].items():
        label = {
            "graph": "on a name",
            "text": "on nothing",
            "fused": "on meaning and words",
            "-": "no answer at all",
        }[path]
        out.append(f"    {label:<18} {stat['hits']}/{stat['n']} hit")
    out.append("")
    out.append("  hits, by the passage that answered")
    out.append(f"    {'a resolved name':<18} {summary['by_answer']['graph']}")
    out.append(f"    {'a Lucene score':<18} {summary['by_answer']['text']}")
    if "fused" in summary["by_answer"]:
        out.append(f"    {'meaning and words':<18} {summary['by_answer']['fused']}")
    if summary["by_needs"]:
        out.append("  the prediction against the outcome")
        out.append(
            f"    {'needs':<8} {'n':>3} {'hit':>5} {'anchored':>9} "
            f"{'ans:graph':>10} {'ans:text':>9}"
        )
        for needs, stat in summary["by_needs"].items():
            out.append(
                f"    {needs:<8} {stat['n']:>3} {stat['hits']:>5} "
                f"{stat['anchored']:>9} {stat['answered_by_graph']:>10} "
                f"{stat['answered_by_text']:>9}"
            )
        out.append("")

    out.append(f"  questions            {summary['total']}")
    out.append(f"  answerable           {summary['answerable']}")
    out.append(f"  anchored             {summary['anchored']}/{summary['answerable']}")
    out.append(f"  recall (all)         {summary['recall_overall']:.0%}")
    out.append(f"  recall (anchored)    {summary['recall_anchored']:.0%}")
    out.append(f"  MRR                  {summary['mrr']:.2f}")
    of = f"  (of {summary['answerable']} answerable)"
    out.append(f"  first hit            {summary['first_hit']:.0%}{of}")
    out.append(f"  top 3                {summary['top3']:.0%}{of}")
    none = summary["no_answer"]
    if none["n"] > 0:
        line = f"  not in the books: {none['empty']} of {none['n']} came back empty"
        if none["returned_ids"]:
            line += f" (returned something: {', '.join(none['returned_ids'])})"
        out.append(line)
    out.append(f"  lookup median        {summary['median_seconds']:.3f}s")
    out.append(f"  lookup slowest       {summary['slowest_seconds']:.3f}s")
    out.append("")
    out.append(f"  no anchor            {summary['no_anchor'] or '-'}")
    out.append(f"  anchored but missed  {summary['anchored_but_missed'] or '-'}")

    if verbose:
        out.append("")
        out.append("  -- misses in detail ------------------------------------")
        for row in rows:
            if row["hit"]:
                continue
            out.append(f"  {row['id']}  {row['question']}")
            out.append(f"       gold      {row['gold']}")
            out.append(f"       retrieved {row['retrieved'] or '(nothing)'}")
            out.append(f"       anchors   {row['anchors'] or '(none)'}")
            if row["miss_reason"]:
                out.append(f"       reason    {row['miss_reason']}")
            if row["ambiguous"]:
                out.append(f"       ambiguous {row['ambiguous']}")
    return "\n".join(out)


def system_books(key: str) -> tuple[str, ...]:
    """The books of one game system, searched together as that system's rules."""
    from backend.system import get_system

    return tuple(doc.prefix for doc in get_system(key).RULE_DOCUMENTS.values())


def system_questions(key: str) -> Path:
    """Where a system keeps its eval, by its own module (the 5e default has none)."""
    from backend.system import get_system

    return getattr(get_system(key), "EVAL_QUESTIONS", DEFAULT_QUESTIONS)


def book_of(question: dict) -> str:
    """Which book holds this question's answer, read off its gold section id prefix."""
    sections = question["sections"]
    if not sections:
        # No gold (the book cannot answer it): the question names its book.
        return str(question["book"])
    first = sections[0] if isinstance(sections, list) else sections
    return str(first).split(":", 1)[0]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--questions", type=Path, default=None,
                        help="default: the system's own set, else the adventure set")
    parser.add_argument(
        "--system", help="score every book of this game system as one rulebook, "
                         "e.g. 13th-age-2e; the answer may be in any of them")
    parser.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT,
        help="passages per question; defaults to what the retriever ships with",
    )
    parser.add_argument("--verbose", action="store_true", help="print every miss in full")
    parser.add_argument(
        "--book", help="run only the questions whose answers are in this book"
    )
    parser.add_argument(
        "--save", type=Path, metavar="PATH",
        help="record this run as JSON, for a later --compare",
    )
    parser.add_argument(
        "--embeddings", choices=("on", "off"),
        help="override the settings switch, to score the lookup both ways",
    )
    parser.add_argument(
        "--searches", type=Path, metavar="FILE",
        help="score the searches the DM wrote (record_rule_searches), through the "
             "tool's own merge, instead of the player's raw wording",
    )
    parser.add_argument("--label", default="", help="what this run is testing")
    parser.add_argument(
        "--check-gold", action="store_true",
        help="exit 1 if a gold id names no section in the graph (a typo in the "
             "question file, not a retrieval miss), before anything is scored",
    )
    parser.add_argument(
        "--check", type=Path, metavar="BASELINE",
        help="exit 1 if first-hit, top-3 or any question's first-hit fell "
             "below this saved baseline (the CI gate)",
    )
    parser.add_argument(
        "--max-median", type=float, metavar="SECONDS",
        help="exit 1 if the median lookup took longer than this",
    )
    parser.add_argument(
        "--max-slowest", type=float, metavar="SECONDS",
        help="exit 1 if any single lookup took longer than this",
    )
    parser.add_argument(
        "--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"),
        help="report what moved between two saved runs. Spends nothing and "
             "reads no graph.",
    )
    return parser


def _print_by_book(rows: list[dict], questions: list[dict], books: list[str]) -> None:
    """Per-book figures too: a mixed headline is comparable to neither book."""
    if len(books) <= 1:
        return
    print()
    print("  by book")
    for book in books:
        subset = [r for r, q in zip(rows, questions) if book_of(q) == book]
        found = summarize(subset)
        print(
            f"    {book:8} {len(subset):3} questions   "
            f"recall {found['recall_overall']:.0%} all, "
            f"{found['recall_anchored']:.0%} anchored   "
            f"anchored {found['anchored']}/{found['answerable']}   "
            f"MRR {found['mrr']:.2f}"
        )


def main() -> int:
    args = _parser().parse_args()

    if args.compare:
        return _compare(*args.compare)

    questions_path = args.questions or (
        system_questions(args.system) if args.system else DEFAULT_QUESTIONS)
    questions = yaml.safe_load(questions_path.read_text())["questions"]
    if args.book:
        questions = [q for q in questions if book_of(q) == args.book]
        if not questions:
            print(f"no questions with gold sections in {args.book!r}")
            return 2

    if args.check_gold:
        missing = _missing_gold(questions)
        if missing:
            print("gold ids that name no section:")
            for qid, section_id in missing:
                print(f"  {qid}  {section_id}")
            return 1
        print(f"every gold id exists ({len(questions)} questions)")

    recorded = load_searches(args.searches) if args.searches else None
    if recorded is not None:
        missing = [q["id"] for q in questions if not recorded.get(q["id"])]
        if missing:
            raise SystemExit(f"no recorded searches for: {', '.join(missing)}")
    rows = _run(questions, args.limit, args.embeddings,
                system=system_books(args.system) if args.system else None,
                recorded=recorded)
    books = sorted({book_of(q) for q in questions})
    print(f"canon retrieval @ limit={args.limit}, {len(questions)} questions")
    print()
    print(render(rows, summarize(rows), verbose=args.verbose))

    _print_by_book(rows, questions, books)
    if args.save:
        _save(args.save, args.label, args.limit, questions, rows, books)
        print(f"\n  saved to {args.save}")
    status = check_speed(rows, median_max=args.max_median, slowest_max=args.max_slowest)
    if args.check:
        status = check_baseline(args.check, rows) or status
    return status


def load_searches(path: Path) -> dict[str, list[str]]:
    """The recorded searches of a pass: question id to the DM's searches."""
    return yaml.safe_load(path.read_text())["searches"]


def run_searches(questions: list[dict], recorded: dict[str, list[str]], retriever,
                 *, limit: int) -> list[dict]:
    """Score each question on the searches the DM wrote, merged as the tool merges them.

    The time is every search of the question together: the real lookup wait.
    """
    from backend.agents.rules_tool import searched

    missing = [q["id"] for q in questions if not recorded.get(q["id"])]
    if missing:
        raise SystemExit(f"no recorded searches for: {', '.join(missing)}")
    rows = []
    for question in questions:
        started = time.perf_counter()
        result = searched(retriever, recorded[question["id"]], limit=limit)
        seconds = time.perf_counter() - started
        rows.append({**score(question, result), "seconds": seconds})
    return rows


def _run(questions: list[dict], limit: int, embeddings: str | None,
         system: tuple[str, ...] | None = None,
         recorded: dict[str, list[str]] | None = None) -> list[dict]:
    """One retriever per book, chosen by the question's gold id, not a flag.

    With `system`, every question goes to ONE retriever over all of that system's books.
    """
    switch = None if embeddings is None else embeddings == "on"
    from backend.agents.rules_tool import searched

    retrievers: dict[str, CanonRetriever] = {}
    rows = []
    for question in questions:
        book = "+".join(system) if system else book_of(question)
        if book not in retrievers:
            retrievers[book] = CanonRetriever(
                limit=limit, book=system or book, embeddings=switch)
            # Untimed: the model load and first query plans are paid once at startup.
            retrievers[book].retrieve(question["question"])
        started = time.perf_counter()
        if recorded is None:
            result = retrievers[book].retrieve(question["question"])
        else:
            result = searched(retrievers[book], recorded[question["id"]], limit=limit)
        seconds = time.perf_counter() - started
        rows.append({**score(question, result), "seconds": seconds})
    return rows


def check_speed(rows: list[dict], *, median_max: float | None, slowest_max: float | None) -> int:
    """The speed budget: 1 if the median or any single lookup took longer than allowed."""
    median = statistics.median(r["seconds"] for r in rows) if rows else 0.0
    failed = False
    if median_max is not None and median > median_max:
        print(f"  SLOW median lookup {median:.3f}s > {median_max}s")
        failed = True
    if slowest_max is not None:
        for row in rows:
            if row["seconds"] > slowest_max:
                print(f"  SLOW {row['id']} took {row['seconds']:.3f}s > {slowest_max}s")
                failed = True
    return 1 if failed else 0


def _missing_gold(questions: list[dict]) -> list[tuple[str, str]]:
    from backend.core.database import neo4j_session

    wanted = [(q["id"], s) for q in questions for s in q.get("sections") or []]
    with neo4j_session() as session:
        found = {r["id"] for r in session.run(
            "MATCH (s:Section) WHERE s.id IN $ids RETURN s.id AS id",
            {"ids": [s for _, s in wanted]})}
    return [(qid, s) for qid, s in wanted if s not in found]


def check_baseline(baseline: Path, rows: list[dict]) -> int:
    """The gate: no drop from the saved first-hit run. A rise asks for a new baseline.

    Compares per question as well as in total, so one question that flipped to
    a miss is not hidden by another that flipped to a hit.
    """
    saved = json.loads(baseline.read_text())
    if "answerable" not in saved:
        print(f"  {baseline} was scored the old way (every question in the "
              "denominator, no-answer ones counted as misses). Its figures are not "
              "comparable with this run: it must be re-saved with --save before "
              "it can gate.")
        return 1
    current = summarize(rows)
    lost = sorted(
        r["id"] for r in rows
        if saved["first_hit_by_question"].get(r["id"]) and not r["first_hit"]
    )
    dropped = [
        name for name in ("first_hit", "top3")
        if current[name] < saved[name] - 1e-9
    ]
    for name in dropped:
        print(f"  DROP {name}: {saved[name]:.1%} -> {current[name]:.1%}")
    if lost:
        print(f"  DROP questions no longer answered first: {', '.join(lost)}")
    empty_dropped = False
    if "no_answer" in saved and current["no_answer"]["empty"] < saved["no_answer"]["empty"]:
        empty_dropped = True
        print(f"  DROP not-in-the-books questions that came back empty: "
              f"{saved['no_answer']['empty']} -> {current['no_answer']['empty']}"
              f" (returned something: {', '.join(current['no_answer']['returned_ids'])})")
    if dropped or lost or empty_dropped:
        return 1
    gained = current["first_hit"] > saved["first_hit"] + 1e-9
    gained_top3 = current["top3"] > saved["top3"] + 1e-9
    if gained or gained_top3:
        print(f"  RISE: first hit {saved['first_hit']:.1%} -> "
              f"{current['first_hit']:.1%}. Update the baseline in this PR "
              f"(--save {baseline}) so the new score is the floor.")
    else:
        print("  no drop from the saved baseline")
    return 0


def _outcome(row) -> str:
    """One question's result, as the three states the report distinguishes."""
    if not row.get("anchored"):
        return "no-anchor"
    return "hit" if row.get("hit") else "missed"


def _save(path: Path, label: str, limit: int, questions, rows, books) -> None:
    """The run, per question, plus the headline figures.

    No book prose (ids and outcomes only), so baselines can be committed.
    """
    found = summarize(rows)
    payload = {
        "label": label,
        "limit": limit,
        "questions": len(questions),
        "recall_overall": found["recall_overall"],
        "recall_anchored": found["recall_anchored"],
        "anchored": found["anchored"],
        "answerable": found["answerable"],
        "no_answer": found["no_answer"],
        "mrr": found["mrr"],
        "first_hit": found["first_hit"],
        "top3": found["top3"],
        "median_seconds": found["median_seconds"],
        "slowest_seconds": found["slowest_seconds"],
        "first_hit_by_question": {q["id"]: bool(r.get("first_hit"))
                                  for q, r in zip(questions, rows)},
        "by_book": {
            book: summarize([r for r, q in zip(rows, questions)
                             if book_of(q) == book])
            for book in books
        },
        "outcomes": {q["id"]: _outcome(r) for q, r in zip(questions, rows)},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n")


def _compare(before: Path, after: Path) -> int:
    """What moved, by question. Exact, because retrieval is deterministic."""
    a = json.loads(before.read_text())
    b = json.loads(after.read_text())
    for name, was, now in (
        ("recall (all)", a["recall_overall"], b["recall_overall"]),
        ("recall (anchored)", a["recall_anchored"], b["recall_anchored"]),
        ("MRR", a["mrr"], b["mrr"]),
        ("first hit", a.get("first_hit"), b.get("first_hit")),
        ("top 3", a.get("top3"), b.get("top3")),
    ):
        if was is None or now is None:
            continue
        arrow = "->" if was != now else "=="
        print(f"  {name:20} {was:.2%} {arrow} {now:.2%}" if name != "MRR"
              else f"  {name:20} {was:.2f} {arrow} {now:.2f}")
    for label, run in (("before", a), ("after", b)):
        if "answerable" not in run:
            print(f"  note: the {label} file was scored the old way (all questions "
                  "in the denominator); its figures are not comparable with a "
                  "file scored over answerable questions.")
    if "no_answer" in a and "no_answer" in b:
        was, now = a["no_answer"], b["no_answer"]
        print(f"  {'not in the books':20} came back empty {was['empty']} of {was['n']}"
              f" -> {now['empty']} of {now['n']}"
              if was["empty"] != now["empty"] else
              f"  {'not in the books':20} came back empty {was['empty']} of "
              f"{was['n']} == {now['empty']} of {now['n']}")
    moved = {
        qid: (a["outcomes"].get(qid, "absent"), b["outcomes"].get(qid, "absent"))
        for qid in sorted(set(a["outcomes"]) | set(b["outcomes"]))
        if a["outcomes"].get(qid) != b["outcomes"].get(qid)
    }
    if not moved:
        print("\n  no question changed outcome. Retrieval is deterministic, "
              "so this is identical rather than indistinguishable.")
        return 0
    print(f"\n  {len(moved)} question(s) changed outcome:")
    for qid, (was, now) in moved.items():
        print(f"    {qid:6} {was} -> {now}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
