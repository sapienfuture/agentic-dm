"""Fixture tests for tools/workflow/close_out_check.py: no network, no gh."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "workflow"))

import close_out_check as co  # noqa: E402  (path set up just above)

PRS = {
    1: {"state": "MERGED", "draft": False},
    2: {"state": "OPEN", "draft": False},
    3: {"state": "OPEN", "draft": True},
    4: {"state": "CLOSED", "draft": False},
}


def thread(title, **kw):
    return {"title": title, "prs": [], "open_cards": [], "running": None, **kw}


def test_merged_idle_thread_is_clear():
    assert co.judge_thread(thread("a", prs=[1, 4]), PRS)["status"] == "clear"


def test_open_ready_pr_waits_on_seth():
    j = co.judge_thread(thread("a", prs=[2]), PRS)
    assert j["status"] == "waiting" and j["owner"] == "Seth"


def test_draft_pr_waits_on_thread():
    j = co.judge_thread(thread("a", prs=[3]), PRS)
    assert j["status"] == "waiting" and j["owner"] == "a"


def test_unanswered_card_and_running_wait():
    assert co.judge_thread(thread("a", prs=[1], open_cards=["q"]), PRS)["owner"] == "Seth"
    j = co.judge_thread(thread("a", prs=[1], running="eval"), PRS)
    assert j["status"] == "waiting"


def test_unreadable_pr_waits():
    assert co.judge_thread(thread("a", prs=[99]), PRS)["status"] == "waiting"


def test_plan_only_thread_clear_when_plan_landed():
    t = thread("p", plan="docs/plans/x.md")
    assert co.judge_thread(t, PRS, plan_landed=True)["status"] == "clear"
    assert co.judge_thread(t, PRS, plan_landed=False)["status"] == "waiting"
    assert co.judge_thread(t, PRS, plan_landed=None)["status"] == "waiting"


def test_no_prs_and_no_plan_is_clear_only_if_idle():
    assert co.judge_thread(thread("a"), PRS)["status"] == "clear"


def test_clear_thread_the_coordinator_cannot_resolve_needs_seth_click():
    v = co.judge_day([thread("a", prs=[1], can_resolve=False), thread("b", prs=[1])], PRS)
    assert [j["title"] for j in v["seth_clicks"]] == ["a"]
    assert [j["title"] for j in v["clear"]] == ["b"]


def test_day_verdict_and_signature_is_stable():
    ts = [thread("a", prs=[1]), thread("b", prs=[2])]
    v = co.judge_day(ts, PRS)
    assert v["verdict"] == "waiting"
    assert co.signature(v) == co.signature(co.judge_day(list(reversed(ts)), PRS))
    assert co.signature(v) != co.signature(co.judge_day([thread("a", prs=[1])], PRS))
    assert co.judge_day([thread("a", prs=[1])], PRS)["verdict"] == "clear"


def test_render_has_four_parts_and_signature():
    v = co.judge_day([thread("a", prs=[1]), thread("b", prs=[2])], PRS)
    text = co.render(v)
    for part in ("Clear", "Only Seth can click", "Waiting", "Day verdict"):
        assert part in text
    assert text.rstrip().splitlines()[-1] == f"Signature: {co.signature(v)}"


def test_unchanged_signature_prints_quiet_and_exits_2(tmp_path, capsys):
    f = tmp_path / "t.json"
    f.write_text('[{"title": "a", "prs": [1]}]')
    v = co.judge_day([thread("a", prs=[1])], PRS)
    code = co.run(f, last=co.signature(v), pr_states=PRS, plan_landed=lambda p: None)
    assert code == 2
    out = capsys.readouterr().out
    assert out.startswith("quiet:") and len(out.strip().splitlines()) == 1
    assert co.run(f, last="old", pr_states=PRS, plan_landed=lambda p: None) == 0


def test_bad_input_file_is_a_usage_error(tmp_path):
    f = tmp_path / "t.json"
    f.write_text("nope")
    with pytest.raises(SystemExit) as e:
        _ = co.run(f, last=None, pr_states=PRS, plan_landed=lambda p: None)
    assert e.value.code == 1
