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
