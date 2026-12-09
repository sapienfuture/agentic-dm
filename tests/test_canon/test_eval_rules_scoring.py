"""First-hit scoring and the baseline gate for the rules eval (no database)."""

import json
from types import SimpleNamespace

import yaml

from backend.scripts.eval_retrieval import book_of, check_baseline, score, summarize


def _result(ids, anchored=False):
    passages = tuple(SimpleNamespace(section_id=i, path="text") for i in ids)
    return SimpleNamespace(
        passages=passages, section_ids=tuple(ids), anchors=(), dropped=0,
        ambiguous=(), miss_reason="", path="text", terms=(),
        found=bool(ids))


def _q(gold, qid="r01"):
    return {"id": qid, "question": "?", "sections": gold}


def test_first_hit_needs_the_gold_at_rank_one():
    first = score(_q(["a"]), _result(["a", "b"]))
    second = score(_q(["a"]), _result(["b", "a"]))
    assert (first["first_hit"], first["top3"]) == (True, True)
    assert (second["first_hit"], second["top3"]) == (False, True)


def test_gold_beyond_the_third_passage_is_not_top3():
    row = score(_q(["a"]), _result(["x", "y", "z", "a"]))
    assert row["hit"] and not row["top3"]


def test_a_question_the_book_cannot_answer_is_right_only_when_nothing_returns():
    question = _q([], qid="r43")
    assert score(question, _result([]))["first_hit"] is True
    assert score(question, _result(["a"]))["first_hit"] is False


def test_summary_reports_first_hit_and_top3():
    rows = [score(_q(["a"]), _result(["a"])), score(_q(["a"]), _result(["x", "a"]))]
    summary = summarize(rows)
    assert summary["first_hit"] == 0.5 and summary["top3"] == 1.0


def test_book_of_a_question_with_no_gold_comes_from_its_book_field():
    assert book_of({"sections": [], "book": "srd52"}) == "srd52"
    assert book_of({"sections": ["srd52:spells/fireball"]}) == "srd52"


def _baseline(tmp_path, outcomes, first_hit):
    path = tmp_path / "b.json"
    path.write_text(json.dumps({"first_hit": first_hit, "top3": 1.0,
                                "answerable": len(outcomes),
                                "first_hit_by_question": outcomes}))
    return path


def test_the_gate_fails_on_a_lower_first_hit(tmp_path, capsys):
    saved = _baseline(tmp_path, {"r01": True, "r02": True}, 1.0)
    rows = [score(_q(["a"], "r01"), _result(["a"])),
            score(_q(["a"], "r02"), _result(["b"]))]
    assert check_baseline(saved, rows) == 1
    assert "r02" in capsys.readouterr().out


def test_the_gate_fails_when_one_question_flips_even_if_another_improves(tmp_path):
    saved = _baseline(tmp_path, {"r01": True, "r02": False}, 0.5)
    rows = [score(_q(["a"], "r01"), _result(["b"])),
            score(_q(["a"], "r02"), _result(["a"]))]
    assert check_baseline(saved, rows) == 1


def test_the_gate_passes_and_asks_for_a_new_baseline_on_a_rise(tmp_path, capsys):
    saved = _baseline(tmp_path, {"r01": False}, 0.0)
    rows = [score(_q(["a"], "r01"), _result(["a"]))]
    assert check_baseline(saved, rows) == 0
    assert "update" in capsys.readouterr().out.lower()


def test_every_rules_question_names_one_section_or_expects_nothing():
    questions = yaml.safe_load(open("evals/rules-questions.yaml"))["questions"]
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)) >= 40
    for q in questions:
        assert q["sections"] or q["needs"] == "none"
        assert all(s.startswith("srd52:") and "#" not in s for s in q["sections"])


def test_the_report_shows_first_hit_and_top3():
    from backend.scripts.eval_retrieval import render
    rows = [score(_q(["a"]), _result(["a"]))]
    text = render(rows, summarize(rows), verbose=False)
    assert "first hit            100%" in text and "top 3                100%" in text


def test_the_gate_says_so_when_nothing_moved(tmp_path, capsys):
    saved = _baseline(tmp_path, {"r01": True}, 1.0)
    assert check_baseline(saved, [score(_q(["a"], "r01"), _result(["a"]))]) == 0
    assert "no drop" in capsys.readouterr().out


class _Retriever:
    """Stands in for the graph retriever: the scorer's own flow is under test."""

    def __init__(self, **options):
        self.options = options

    def retrieve(self, _question):
        return _result(["srd52:spells/fireball"])


def _write_questions(tmp_path):
    path = tmp_path / "q.yaml"
    path.write_text(yaml.safe_dump({"questions": [
        {"id": "r01", "question": "?", "sections": ["srd52:spells/fireball"]}]}))
    return path


def test_the_command_saves_a_run_and_gates_on_it(tmp_path, monkeypatch, capsys):
    import sys

    from backend.scripts import eval_retrieval

    monkeypatch.setattr(eval_retrieval, "CanonRetriever", _Retriever)
    questions, saved = _write_questions(tmp_path), tmp_path / "run.json"
    monkeypatch.setattr(sys, "argv", ["x", "--questions", str(questions),
                                      "--save", str(saved)])
    assert eval_retrieval.main() == 0
    assert json.loads(saved.read_text())["first_hit"] == 1.0

    monkeypatch.setattr(sys, "argv", ["x", "--questions", str(questions),
                                      "--check", str(saved)])
    assert eval_retrieval.main() == 0

    monkeypatch.setattr(eval_retrieval, "CanonRetriever", type(
        "R", (), {"__init__": lambda self, **_options: None,
                  "retrieve": lambda self, _q: _result(["other"])}))
    assert eval_retrieval.main() == 1


def test_the_command_refuses_to_score_when_a_gold_id_names_no_section(
        tmp_path, monkeypatch, capsys):
    import sys

    from backend.scripts import eval_retrieval

    monkeypatch.setattr(eval_retrieval, "_missing_gold",
                        lambda _questions: [("r01", "srd52:spells/fireball")])
    monkeypatch.setattr(sys, "argv", ["x", "--questions",
                                      str(_write_questions(tmp_path)), "--check-gold"])
    assert eval_retrieval.main() == 1
    assert "srd52:spells/fireball" in capsys.readouterr().out

    monkeypatch.setattr(eval_retrieval, "_missing_gold", lambda _questions: [])
    monkeypatch.setattr(eval_retrieval, "CanonRetriever", _Retriever)
    assert eval_retrieval.main() == 0


def test_missing_gold_reads_the_graph():
    from backend.core.database import neo4j_session
    from backend.scripts.eval_retrieval import _missing_gold

    with neo4j_session() as session:
        session.run("MATCH (s:Section {id:'pytest-gold:a/b'}) DETACH DELETE s").consume()
        session.run("CREATE (:Section {id:'pytest-gold:a/b'})").consume()
    try:
        assert _missing_gold([{"id": "q", "sections": ["pytest-gold:a/b", "pytest-gold:x"]}]
                             ) == [("q", "pytest-gold:x")]
    finally:
        with neo4j_session() as session:
            session.run("MATCH (s:Section {id:'pytest-gold:a/b'}) DETACH DELETE s").consume()


def test_every_lookup_is_timed_and_the_summary_gives_median_and_slowest(monkeypatch):
    from backend.scripts import eval_retrieval

    monkeypatch.setattr(eval_retrieval, "CanonRetriever", _Retriever)
    questions = [{"id": f"r{n}", "question": "?", "sections": ["srd52:spells/fireball"]}
                 for n in range(3)]
    rows = eval_retrieval._run(questions, 8, None)
    assert all(row["seconds"] >= 0 for row in rows)
    rows[0]["seconds"], rows[1]["seconds"], rows[2]["seconds"] = 0.1, 0.5, 0.2
    summary = summarize(rows)
    assert summary["median_seconds"] == 0.2 and summary["slowest_seconds"] == 0.5


def test_the_speed_budget_fails_a_slow_median_or_a_slow_lookup(capsys):
    from backend.scripts.eval_retrieval import check_speed

    def rows(*seconds):
        return [{"id": f"r{n}", "seconds": s} for n, s in enumerate(seconds)]

    assert check_speed(rows(0.1, 0.2, 0.9), median_max=0.3, slowest_max=1.0) == 0
    assert check_speed(rows(0.4, 0.4, 0.4), median_max=0.3, slowest_max=1.0) == 1
    assert check_speed(rows(0.1, 0.1, 1.2), median_max=0.3, slowest_max=1.0) == 1
    assert "r2" in capsys.readouterr().out


def test_the_command_saves_the_timing_and_enforces_the_budget(tmp_path, monkeypatch):
    import sys

    from backend.scripts import eval_retrieval

    monkeypatch.setattr(eval_retrieval, "CanonRetriever", _Retriever)
    questions, saved = _write_questions(tmp_path), tmp_path / "run.json"
    monkeypatch.setattr(sys, "argv", ["x", "--questions", str(questions),
                                      "--save", str(saved), "--max-median", "5",
                                      "--max-slowest", "5"])
    assert eval_retrieval.main() == 0
    run = json.loads(saved.read_text())
    assert {"median_seconds", "slowest_seconds"} <= set(run)
    monkeypatch.setattr(sys, "argv", ["x", "--questions", str(questions),
                                      "--max-median", "-1"])
    assert eval_retrieval.main() == 1


def test_a_question_with_no_gold_counts_as_a_hit_when_nothing_comes_back():
    question = _q([], qid="r43")
    empty, full = score(question, _result([])), score(question, _result(["a"]))
    assert empty["hit"] is True and full["hit"] is False
    # Graded apart from the answerable figures: counted as empty, not as recall.
    assert summarize([empty])["no_answer"]["empty"] == 1
    assert summarize([empty])["recall_overall"] == 0.0


def test_the_one_time_warm_up_is_not_counted_as_a_lookup(monkeypatch):
    """Loading the embedding model and planning the first queries happen once per run.

    A running DM pays that at startup, not on every question, so the eval warms each
    retriever with one untimed lookup and times only the questions themselves.
    """
    import time

    from backend.scripts import eval_retrieval

    class Cold(_Retriever):
        warmed = False

        def retrieve(self, question):
            if not Cold.warmed:
                Cold.warmed = True
                time.sleep(0.3)
            return super().retrieve(question)

    monkeypatch.setattr(eval_retrieval, "CanonRetriever", Cold)
    questions = [{"id": "r01", "question": "?", "sections": ["srd52:spells/fireball"]}]
    rows = eval_retrieval._run(questions, limit=8, embeddings="on")
    assert len(rows) == 1 and rows[0]["seconds"] < 0.1


# --- no-answer questions are graded apart from the answerable ones -----------------


def _mixed_rows():
    """Two answerable (one first hit, one miss) and two no-answer (one empty, one not)."""
    return [
        score(_q(["a"], "r01"), _result(["a"])),
        score(_q(["a"], "r02"), _result(["x", "y"])),
        score(_q([], "r03"), _result([])),
        score(_q([], "r04"), _result(["z"])),
    ]


def test_the_headline_counts_answerable_questions_only():
    summary = summarize(_mixed_rows())
    assert summary["total"] == 4 and summary["answerable"] == 2
    assert summary["first_hit"] == 0.5 and summary["top3"] == 0.5
    assert summary["hits"] == 1
    assert summary["recall_overall"] == 0.5
    assert summary["mrr"] == 0.5


def test_a_no_answer_question_does_not_lift_or_lower_the_answerable_figures():
    answerable = _mixed_rows()[:2]
    assert {k: summarize(_mixed_rows())[k] for k in ("first_hit", "top3", "mrr")} == {
        k: summarize(answerable)[k] for k in ("first_hit", "top3", "mrr")}


def test_the_no_answer_figure_counts_empty_returns_by_id():
    summary = summarize(_mixed_rows())
    assert summary["no_answer"] == {
        "n": 2, "empty": 1, "empty_ids": ["r03"], "returned_ids": ["r04"]}


def test_by_path_and_by_needs_count_answerable_rows_only():
    rows = _mixed_rows()
    summary = summarize(rows)
    assert sum(g["n"] for g in summary["by_path"].values()) == 2
    assert sum(g["n"] for g in summary["by_needs"].values()) <= 2


def test_recall_anchored_is_over_anchored_answerable_rows():
    anchored_answerable = {**score(_q(["a"], "r01"), _result(["a"])), "anchored": True}
    anchored_no_answer = {**score(_q([], "r02"), _result(["z"])), "anchored": True}
    summary = summarize([anchored_answerable, anchored_no_answer])
    assert summary["recall_anchored"] == 1.0


def test_the_per_question_first_hit_still_covers_no_answer_questions(tmp_path):
    from backend.scripts.eval_retrieval import _save

    rows = _mixed_rows()
    questions = [_q(["a"], "r01"), _q(["a"], "r02"), {**_q([], "r03"), "book": "b"},
                 {**_q([], "r04"), "book": "b"}]
    out = tmp_path / "run.json"
    _save(out, "", 8, questions, rows, ["a", "b"])
    saved = json.loads(out.read_text())
    assert saved["first_hit_by_question"] == {
        "r01": True, "r02": False, "r03": True, "r04": False}
    assert saved["answerable"] == 2
    assert saved["no_answer"]["empty_ids"] == ["r03"]
    assert saved["by_book"]["b"]["no_answer"]["n"] == 2


def test_the_report_says_answerable_and_prints_the_no_answer_line():
    from backend.scripts.eval_retrieval import render

    rows = _mixed_rows()
    text = render(rows, summarize(rows), verbose=False)
    assert "of 2 answerable" in text
    assert "not in the books: 1 of 2 came back empty" in text
    assert "r04" in text.split("not in the books")[1]


def test_the_report_has_no_no_answer_line_when_there_are_none():
    from backend.scripts.eval_retrieval import render

    rows = [score(_q(["a"]), _result(["a"]))]
    assert "not in the books" not in render(rows, summarize(rows), verbose=False)


def _scored_baseline(tmp_path, outcomes, first_hit, *, empty=None, answerable=1):
    saved = {"first_hit": first_hit, "top3": 1.0, "answerable": answerable,
             "first_hit_by_question": outcomes}
    if empty is not None:
        saved["no_answer"] = {"n": 2, "empty": empty, "empty_ids": [], "returned_ids": []}
    path = tmp_path / "b.json"
    path.write_text(json.dumps(saved))
    return path


def test_the_gate_fails_when_the_empty_count_drops(tmp_path, capsys):
    saved = _scored_baseline(tmp_path, {"r01": True, "r03": True, "r04": True}, 1.0,
                             empty=2)
    rows = [score(_q(["a"], "r01"), _result(["a"])),
            score(_q([], "r03"), _result([])),
            score(_q([], "r04"), _result(["z"]))]
    assert check_baseline(saved, rows) == 1
    out = capsys.readouterr().out
    assert "DROP" in out and "r04" in out


def test_the_gate_passes_when_the_empty_count_holds(tmp_path):
    saved = _scored_baseline(tmp_path, {"r01": True, "r03": False}, 1.0, empty=0)
    rows = [score(_q(["a"], "r01"), _result(["a"])),
            score(_q([], "r03"), _result(["z"]))]
    assert check_baseline(saved, rows) == 0


def test_the_gate_refuses_a_baseline_scored_the_old_way(tmp_path, capsys):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"first_hit": 0.5, "top3": 0.5,
                                "first_hit_by_question": {"r01": True}}))
    assert check_baseline(path, [score(_q(["a"], "r01"), _result(["a"]))]) == 1
    out = capsys.readouterr().out
    assert "old way" in out and "re-saved" in out
