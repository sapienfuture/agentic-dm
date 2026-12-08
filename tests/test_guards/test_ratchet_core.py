"""The shared shrink-only machinery: new fails, stale fails, the baseline can't grow."""

import json

import guard_common as gc


def test_list_new_offender_fails_and_clean_passes():
    assert gc.list_problems(["a", "b"], ["a"], None, "x")  # b is new
    assert gc.list_problems(["a"], ["a"], None, "x") == []


def test_list_stale_entry_fails():
    problems = gc.list_problems(["a"], ["a", "gone"], None, "x")
    assert any("gone" in p for p in problems)


def test_list_baseline_must_be_sorted_and_unique():
    assert gc.list_problems(["a", "b"], ["b", "a"], None, "x")
    assert gc.list_problems(["a"], ["a", "a"], None, "x")


def test_list_baseline_cannot_grow_against_main():
    problems = gc.list_problems(["a", "b"], ["a", "b"], ["a"], "x")
    assert any("b" in p for p in problems)
    assert gc.list_problems(["a"], ["a"], ["a", "b"], "x") == []  # shrinking is the point


def test_counts_more_fails_fewer_is_stale_equal_passes():
    base = {"a.py": {"todo": 2}}
    assert gc.counts_problems({"a.py": {"todo": 3}}, base, None, "x")
    assert gc.counts_problems({"a.py": {"todo": 1}}, base, None, "x")  # stale
    assert gc.counts_problems({"a.py": {"todo": 2}}, base, None, "x") == []


def test_counts_new_file_and_gone_file():
    base = {"a.py": {"todo": 1}}
    assert gc.counts_problems({"a.py": {"todo": 1}, "b.py": {"todo": 1}}, base, None, "x")
    assert gc.counts_problems({}, base, None, "x")  # a.py cleaned up: shrink the baseline


def test_counts_cannot_grow_against_main():
    main = {"a.py": {"todo": 1}}
    assert gc.counts_problems({"a.py": {"todo": 2}}, {"a.py": {"todo": 2}}, main, "x")
    assert gc.counts_problems({"a.py": {"todo": 1}}, {"a.py": {"todo": 1}}, main, "x") == []


def test_shares_rules():
    base = {"a.py": 0.2}
    assert gc.shares_problems({"a.py": 0.2}, base, None, "x") == []
    assert gc.shares_problems({"a.py": 0.2005}, base, None, "x") == []  # inside tolerance
    assert gc.shares_problems({"a.py": 0.25}, base, None, "x")  # grew
    assert gc.shares_problems({"a.py": 0.17}, base, None, "x")  # stale: dropped 0.03
    assert gc.shares_problems({"a.py": 0.19}, base, None, "x") == []  # small drop is fine
    assert gc.shares_problems({}, base, None, "x")  # file gone: stale
    assert gc.shares_problems({"a.py": 0.2, "n.py": 0.26}, base, None, "x")  # new file too chatty
    assert gc.shares_problems({"a.py": 0.2, "n.py": 0.25}, base, None, "x") == []
    assert gc.shares_problems({"a.py": 0.2}, {"a.py": 0.3}, {"a.py": 0.2}, "x")  # grew vs main


def test_ratchet_write_switch_refuses_new_and_shrinks_otherwise(tmp_path, monkeypatch):
    path = tmp_path / "b.json"
    path.write_text(json.dumps(["a", "gone"]))
    monkeypatch.setenv("GUARDS_WRITE_BASELINE", "1")
    assert gc.ratchet("list", ["a", "new"], path, lambda: None, "x")  # refuses
    assert json.loads(path.read_text()) == ["a", "gone"]
    assert gc.ratchet("list", ["a"], path, lambda: None, "x") == []
    assert json.loads(path.read_text()) == ["a"]
    monkeypatch.delenv("GUARDS_WRITE_BASELINE")
    assert gc.ratchet("list", ["a"], path, lambda: None, "x") == []


def test_ratchet_missing_baseline_fails_without_switch_and_is_created_with_it(
    tmp_path, monkeypatch
):
    path = tmp_path / "sub" / "b.json"
    monkeypatch.delenv("GUARDS_WRITE_BASELINE", raising=False)
    assert gc.ratchet("list", ["a"], path, lambda: None, "x")
    monkeypatch.setenv("GUARDS_WRITE_BASELINE", "1")
    assert gc.ratchet("list", ["a"], path, lambda: None, "x") == []
    assert json.loads(path.read_text()) == ["a"]


def test_tracked_py_skips_data_and_untracked(repo):
    repo({"a.py": "x = 1\n", "data/b.py": "x = 1\n", "c.txt": "x"})
    (repo.root / "u.py").write_text("x = 1\n")
    assert gc.tracked_py(repo.root) == ["a.py"]


def test_main_baseline_reads_origin_main_or_none(repo):
    repo({"b.json": "[1]"})
    assert gc.main_json(repo.root, "b.json", ref="main") == [1]
    assert gc.main_json(repo.root, "nope.json", ref="main") is None
    assert gc.main_json(repo.root, "b.json", ref="no-such-ref") is None
