"""Tests for tools/merge_desk.py, the merge desk's mechanical steps.

Each test builds a throwaway bare "origin" with a real git history and a fake
GitHub that merges by squashing into that origin, so the tree comparison runs
on real trees. No Neo4j, no network.
"""

import argparse
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from tests.test_guards.helpers import git

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("merge_desk", ROOT / "tools" / "merge_desk.py")
merge_desk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(merge_desk)


def _write(root, files):
    for rel, body in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)


def _desk_git(cwd, *args):
    try:
        return git(cwd, *args)
    except subprocess.CalledProcessError as exc:
        raise merge_desk.DeskError(exc.stderr) from exc


class FakeGitHub:
    """The GitHub side of the desk: PR heads, CI runs, pinned squash merges."""

    def __init__(self, origin, scratch):
        self.origin = origin
        self.scratch = scratch
        self.prs = {}
        self.runs = {}
        self.main_runs = {}
        self.main_default = "success"
        self.refuse = set()
        self.squash_extra = {}
        self.merge_calls = []
        self.after_merge = None
        self.deleted = []

    def pr(self, number):
        return dict(self.prs[number])

    def run_conclusion(self, sha):
        return self.runs.get(sha)

    def main_conclusion(self, sha):
        return self.main_runs.get(sha, self.main_default)

    def merge(self, number, sha, method):
        self.merge_calls.append((number, sha, method))
        if number in self.refuse:
            raise merge_desk.DeskError(f"405: PR {number} is not mergeable")
        if self.prs[number]["head_sha"] != sha:
            raise merge_desk.DeskError(f"409: head of PR {number} is not {sha}")
        git(self.scratch, "fetch", "-q", "origin", "main", f"refs/pull/{number}/head")
        git(self.scratch, "checkout", "-q", "-B", "main", "origin/main")
        git(self.scratch, "merge", "-q", "--squash", sha)
        if self.squash_extra:
            _write(self.scratch, self.squash_extra)
            git(self.scratch, "add", "-A")
        git(self.scratch, "commit", "-q", "-m", f"PR {number} (squash)")
        git(self.scratch, "push", "-q", "origin", "main")
        self.prs[number]["state"] = "closed"
        if self.after_merge:
            self.after_merge(number)


@pytest.fixture
def world(tmp_path):
    """A bare origin with main, a desk clone, a PR-author clone and a fake GitHub."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    author = tmp_path / "author"
    git(tmp_path, "clone", "-q", str(origin), str(author))
    git(author, "checkout", "-q", "-b", "main")
    _write(author, {"README.md": "base\n", "app.py": "x = 1\n"})
    git(author, "add", "-A")
    git(author, "commit", "-q", "-m", "base")
    git(author, "push", "-q", "origin", "main")
    scratch = tmp_path / "scratch"
    git(tmp_path, "clone", "-q", str(origin), str(scratch))
    desk_dir = tmp_path / "desk"
    git(tmp_path, "clone", "-q", str(origin), str(desk_dir))
    gh = FakeGitHub(origin, scratch)

    class World:
        pass

    w = World()
    w.origin, w.author, w.gh = origin, author, gh
    w.desk = merge_desk.Desk(
        desk_dir,
        gh,
        state_path=tmp_path / "state.json",
        git=lambda *a: _desk_git(desk_dir, *a),
        clock=lambda: "20261208-230000",
    )

    def open_pr(number, files, base="main", draft=False, green=True):
        git(author, "fetch", "-q", "origin", "main" if base == "main" else f"refs/pull/{base}")
        start = "origin/main" if base == "main" else "FETCH_HEAD"
        git(author, "checkout", "-q", "-B", f"pr{number}", start)
        _write(author, files)
        git(author, "add", "-A")
        git(author, "commit", "-q", "-m", f"pr {number}")
        sha = git(author, "rev-parse", "HEAD").strip()
        git(author, "push", "-q", "-f", "origin", f"HEAD:refs/pull/{number}/head")
        base_ref = "main" if base == "main" else f"branch-of-{base}"
        gh.prs[number] = {"head_sha": sha, "draft": draft, "state": "open", "base_ref": base_ref}
        gh.runs[sha] = "success" if green else "failure"
        return sha

    def push_main(files):
        git(author, "fetch", "-q", "origin", "main")
        git(author, "checkout", "-q", "-B", "main", "origin/main")
        _write(author, files)
        git(author, "add", "-A")
        git(author, "commit", "-q", "-m", "someone else on main")
        git(author, "push", "-q", "origin", "main")

    def remote_branches():
        out = git(author, "ls-remote", "--heads", "origin")
        return sorted(line.split("refs/heads/")[1] for line in out.splitlines())

    w.open_pr, w.push_main, w.remote_branches = open_pr, push_main, remote_branches
    return w


def _green(w, trial):
    w.gh.runs[trial.trial_sha] = "success"


def test_trial_merges_tapped_heads_in_order_and_pushes_a_trial_branch(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    assert trial.branch == "desk/trial-20261208-230000"
    assert [e.number for e in trial.entries] == [1, 2]
    assert "desk/trial-20261208-230000" in world.remote_branches()
    tree = git(world.origin, "ls-tree", "-r", "--name-only", trial.trial_sha)
    assert {"a.py", "b.py", "app.py"} <= set(tree.split())


def test_a_changed_head_drops_the_pr(world):
    tapped = world.open_pr(1, {"a.py": "a = 1\n"})
    world.open_pr(1, {"a.py": "a = 2\n"})  # a new commit after the tap
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, tapped), (2, b)])
    assert [e.number for e in trial.entries] == [2]
    assert trial.dropped[0][0] == 1 and "new tap" in trial.dropped[0][1]


def test_a_draft_or_closed_pr_is_dropped(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"}, draft=True)
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    world.gh.prs[2]["state"] = "closed"
    trial = world.desk.trial([(1, a), (2, b)])
    assert trial.entries == []
    assert sorted(n for n, _ in trial.dropped) == [1, 2]


def test_a_conflicting_pr_is_dropped_and_the_rest_still_trial(world):
    a = world.open_pr(1, {"app.py": "x = 2\n"})
    b = world.open_pr(2, {"app.py": "x = 3\n"})
    c = world.open_pr(3, {"c.py": "c = 1\n"})
    trial = world.desk.trial([(1, a), (2, b), (3, c)])
    assert [e.number for e in trial.entries] == [1, 3]
    assert trial.dropped[0][0] == 2 and "conflict" in trial.dropped[0][1]


def test_a_stacked_child_is_held_while_its_parent_is_open(world):
    parent = world.open_pr(1, {"a.py": "a = 1\n"})
    child = world.open_pr(2, {"a2.py": "a2 = 1\n"}, base="1/head")
    trial = world.desk.trial([(1, parent), (2, child)])
    assert [e.number for e in trial.entries] == [1]
    assert trial.held[0][0] == 2 and "parent" in trial.held[0][1]


def test_tap_pairs_must_be_pinned_to_a_full_sha():
    with pytest.raises(merge_desk.DeskError):
        merge_desk.parse_pairs(["12"])
    with pytest.raises(merge_desk.DeskError):
        merge_desk.parse_pairs(["12:abc1234"])
    sha = "a" * 40
    assert merge_desk.parse_pairs([f"12:{sha}"]) == [(12, sha)]


def test_land_merges_each_pr_pinned_to_its_tapped_commit(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    _green(world, trial)
    result = world.desk.land(trial)
    assert result.landed == [1, 2]
    assert world.gh.merge_calls == [(1, a, "squash"), (2, b, "squash")]
    assert result.tree_matches is True


def test_land_waits_while_the_trial_run_is_not_green(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    world.gh.runs[trial.trial_sha] = None
    assert "still running" in world.desk.land(trial).stopped
    world.gh.runs[trial.trial_sha] = "failure"
    assert "red" in world.desk.land(trial).stopped
    assert world.gh.merge_calls == []


def test_a_moved_main_stops_landing(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    _green(world, trial)
    world.push_main({"other.py": "o = 1\n"})
    result = world.desk.land(trial)
    assert result.landed == []
    assert "main moved" in result.stopped
    assert world.gh.merge_calls == []


def test_a_red_main_stops_landing(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    _green(world, trial)
    world.gh.main_default = "failure"
    result = world.desk.land(trial)
    assert result.landed == [] and "main is red" in result.stopped


def test_a_red_main_lets_only_a_named_fix_land_alone(world):
    fix = world.open_pr(1, {"fix.py": "f = 1\n"})
    trial = world.desk.trial([(1, fix)])
    _green(world, trial)
    world.gh.main_default = "failure"
    assert world.desk.land(trial, fix=1).landed == [1]


def test_a_head_that_changes_after_the_trial_stops_before_any_merge(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    _green(world, trial)
    world.open_pr(2, {"b.py": "b = 2\n"})
    result = world.desk.land(trial)
    assert result.landed == []
    assert "PR 2" in result.stopped
    assert world.gh.merge_calls == []


def test_a_tree_mismatch_after_landing_stops_and_reports(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    _green(world, trial)
    world.gh.squash_extra = {"stray.py": "s = 1\n"}  # GitHub's merge differs from git's
    result = world.desk.land(trial)
    assert result.tree_matches is False
    assert "tree" in result.stopped and "stray.py" in result.stopped


def test_main_moving_between_merges_stops_before_the_next_merge(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    _green(world, trial)
    # Someone pushes to main between the desk's two merges.
    world.gh.after_merge = lambda n: n == 1 and world.push_main({"stray.py": "s = 1\n"})
    result = world.desk.land(trial)
    assert result.landed == [1]
    assert "moved between" in result.stopped
    assert world.gh.merge_calls == [(1, a, "squash")]


def test_a_repeated_pr_number_is_refused():
    sha = "a" * 40
    with pytest.raises(merge_desk.DeskError, match="twice"):
        merge_desk.parse_pairs([f"12:{sha}", f"12:{sha}"])


def test_a_head_already_on_main_is_dropped(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    world.push_main({"z.py": "z = 1\n"})
    git(
        world.author, "push", "-q", "origin", f"{a}:refs/heads/main", "--force"
    )  # main now holds PR 1
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    assert [e.number for e in trial.entries] == [2]
    assert trial.dropped[0][0] == 1 and "already" in trial.dropped[0][1]


def test_a_red_batch_whose_prs_are_each_green_alone_lands_only_the_first(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    c = world.open_pr(3, {"c.py": "c = 1\n"})
    batch = world.desk.trial([(1, a), (2, b), (3, c)])
    world.gh.runs[batch.trial_sha] = "failure"
    solos = world.desk.solo_trials(batch)
    assert [s.entries[0].number for s in solos] == [1, 2, 3]
    assert len({s.branch for s in solos}) == 3
    for s in solos:
        _green(world, s)
    plan = world.desk.after_red_batch(batch, solos)
    assert [e.number for e in plan.land.entries] == [1]
    assert plan.back_to_thread == []
    assert plan.requeue == [(2, b), (3, c)]
    assert world.desk.land(plan.land).landed == [1]
    assert world.gh.merge_calls == [(1, a, "squash")]


def test_a_red_batch_sends_prs_red_alone_back_to_their_threads(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    batch = world.desk.trial([(1, a), (2, b)])
    world.gh.runs[batch.trial_sha] = "failure"
    solos = world.desk.solo_trials(batch)
    world.gh.runs[solos[0].trial_sha] = "failure"
    world.gh.runs[solos[1].trial_sha] = "success"
    plan = world.desk.after_red_batch(batch, solos)
    assert plan.back_to_thread == [1]
    assert [e.number for e in plan.land.entries] == [2]
    assert plan.requeue == []


def test_a_red_batch_of_one_is_its_own_solo_trial(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    batch = world.desk.trial([(1, a)])
    world.gh.runs[batch.trial_sha] = "failure"
    solos = world.desk.solo_trials(batch)
    assert solos == [batch]
    assert world.desk.after_red_batch(batch, solos).back_to_thread == [1]


def test_after_red_batch_waits_while_a_solo_run_is_running(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    batch = world.desk.trial([(1, a), (2, b)])
    world.gh.runs[batch.trial_sha] = "failure"
    solos = world.desk.solo_trials(batch)
    with pytest.raises(merge_desk.DeskError, match="still running"):
        world.desk.after_red_batch(batch, solos)


def test_cleanup_deletes_only_trial_branches_this_desk_made(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    git(world.author, "push", "-q", "origin", "main:refs/heads/desk/trial-not-ours")
    git(world.author, "push", "-q", "origin", "main:refs/heads/claude/someone")
    trial = world.desk.trial([(1, a)])
    world.desk.state["made"].append("claude/someone")  # a corrupted record is still refused
    world.desk.save_state()
    deleted = world.desk.cleanup()
    assert deleted == [trial.branch]
    assert world.remote_branches() == ["claude/someone", "desk/trial-not-ours", "main"]


def test_state_survives_a_new_desk_object(world, tmp_path):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    saved = json.loads((tmp_path / "state.json").read_text())
    assert saved["made"] == [trial.branch]
    again = merge_desk.Desk(world.desk.workdir, world.gh, state_path=tmp_path / "state.json")
    assert again.state["made"] == [trial.branch]


def test_the_real_client_pins_every_merge_call():
    calls = []
    client = merge_desk.GhClient("o/r", run=lambda args: calls.append(args) or "{}")
    sha = "b" * 40
    client.merge(7, sha, "squash")
    assert calls == [
        [
            "gh",
            "api",
            "-X",
            "PUT",
            "repos/o/r/pulls/7/merge",
            "-f",
            f"sha={sha}",
            "-f",
            "merge_method=squash",
        ]
    ]
    with pytest.raises(merge_desk.DeskError):
        client.merge(7, "abc", "squash")


def test_the_real_client_reads_main_run_for_one_commit():
    seen = []
    out = {"workflow_runs": [{"status": "completed", "conclusion": "failure"}]}
    client = merge_desk.GhClient("o/r", run=lambda args: seen.append(args) or json.dumps(out))
    assert client.main_conclusion("e" * 40) == "failure"
    assert "branch=main" in seen[0][-1] and f"head_sha={'e' * 40}" in seen[0][-1]


def test_the_real_client_reads_a_trial_run_by_sha():
    out = {"workflow_runs": [{"status": "in_progress", "conclusion": None}]}
    client = merge_desk.GhClient("o/r", run=lambda args: json.dumps(out))
    assert client.run_conclusion("c" * 40) is None
    out["workflow_runs"] = []
    assert client.run_conclusion("c" * 40) is None
    out["workflow_runs"] = [{"status": "completed", "conclusion": "success"}]
    assert client.run_conclusion("c" * 40) == "success"


def test_the_desk_commands_pass_the_protected_actions_hook():
    spec = importlib.util.spec_from_file_location(
        "pa", ROOT / ".claude" / "hooks" / "protected_actions.py"
    )
    pa = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pa)
    sha = "d" * 40
    merge = [
        "gh",
        "api",
        "-X",
        "PUT",
        "repos/o/r/pulls/7/merge",
        "-f",
        f"sha={sha}",
        "-f",
        "merge_method=squash",
    ]
    assert pa.check(subprocess.list2cmdline(merge)) is None
    assert pa.check("git push origin HEAD:refs/heads/desk/trial-20261208-230000") is None
    assert pa.check("git push origin --delete desk/trial-20261208-230000") is None


def test_land_waits_for_main_own_check_on_the_current_commit(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    first = world.desk.trial([(1, a)], branch="desk/trial-one")
    _green(world, first)
    assert world.desk.land(first).landed == [1]
    world.gh.main_default = None  # main's run on the new commit is still going
    second = world.desk.trial([(2, b)], branch="desk/trial-two")
    _green(world, second)
    result = world.desk.land(second)
    assert result.landed == [] and "still running" in result.stopped


def test_a_pr_the_desk_cannot_fetch_is_dropped_and_the_rest_still_trial(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    world.gh.prs[9] = {"head_sha": "f" * 40, "draft": False, "state": "open", "base_ref": "main"}
    trial = world.desk.trial([(9, "f" * 40), (1, a)])
    assert [e.number for e in trial.entries] == [1]
    assert trial.dropped[0][0] == 9


def test_trial_refuses_a_dirty_workdir(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    (world.desk.workdir / "README.md").write_text("edited\n")
    with pytest.raises(merge_desk.DeskError, match="clean"):
        world.desk.trial([(1, a)])


def test_a_refused_merge_mid_batch_keeps_the_trial_branch(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    _green(world, trial)
    world.gh.refuse.add(2)
    result = world.desk.land(trial)
    assert result.landed == [1] and "refused PR 2" in result.stopped
    assert world.desk.cleanup() == []
    assert trial.branch in world.remote_branches()
    assert world.desk.cleanup([trial.branch]) == [trial.branch]  # named once reported


def test_cleanup_after_a_landing_deletes_its_trial(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    trial = world.desk.trial([(1, a)])
    _green(world, trial)
    world.desk.land(trial)
    assert world.desk.cleanup() == [trial.branch]


def test_after_red_batch_refuses_a_batch_that_was_not_red(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    batch = world.desk.trial([(1, a), (2, b)])
    _green(world, batch)
    with pytest.raises(merge_desk.DeskError, match="not red"):
        world.desk.after_red_batch(batch, [batch])


def test_after_red_from_the_command_line_on_a_batch_of_one(world, capsys):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    batch = world.desk.trial([(1, a)])
    world.gh.runs[batch.trial_sha] = "failure"
    args = argparse.Namespace(cmd="after-red", branch=batch.branch)
    assert merge_desk._command(world.desk, args) is True
    assert json.loads(capsys.readouterr().out)["back_to_thread"] == [1]


def test_trial_pushes_only_its_own_trial_branch(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    before = git(world.author, "ls-remote", "origin")
    pull_refs = [line for line in before.splitlines() if "refs/pull/" in line]
    world.desk.trial([(1, a)])
    after = git(world.author, "ls-remote", "origin").splitlines()
    assert [line for line in after if "refs/pull/" in line] == pull_refs
    assert [line.split()[1] for line in after if line not in before.splitlines()] == [
        "refs/heads/desk/trial-20261208-230000"
    ]


def test_trial_branch_names_must_match_exactly():
    assert merge_desk.TRIAL_BRANCH.fullmatch("desk/trial-x")
    assert not merge_desk.TRIAL_BRANCH.fullmatch("desk/trial-x\n")
    assert not merge_desk.TRIAL_BRANCH.fullmatch("claude/desk/trial-x")


def test_ci_runs_on_trial_branches_and_never_cancels_main():
    import yaml

    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert "desk/**" in ci[True]["push"]["branches"]
    concurrency = ci["concurrency"]
    assert concurrency["cancel-in-progress"] == "${{ github.ref != 'refs/heads/main' }}"
    assert "github.ref == 'refs/heads/main' && github.sha" in concurrency["group"]


def _commit_on(w, branch, start, files, message):
    """Commit files on a PR branch of the author clone and publish it as the PR head."""
    git(w.author, "checkout", "-q", "-B", branch, start)
    _write(w.author, files)
    git(w.author, "add", "-A")
    git(w.author, "commit", "-q", "-m", message)
    return git(w.author, "rev-parse", "HEAD").strip()


def _publish(w, number, sha):
    git(w.author, "push", "-q", "-f", "origin", f"{sha}:refs/pull/{number}/head")
    w.gh.prs[number] = {"head_sha": sha, "draft": False, "state": "open", "base_ref": "main"}
    w.gh.runs[sha] = "success"


def test_a_child_carrying_a_parent_commit_that_changed_again_is_dropped(world):
    """GitHub squashes, so the child's merge base is older than a --no-ff trial's."""
    git(world.author, "fetch", "-q", "origin", "main")
    first = _commit_on(world, "parent", "origin/main", {"p.py": "v = 1\n"}, "parent 1")
    parent = _commit_on(world, "parent", first, {"p.py": "v = 2\n"}, "parent 2")
    child = _commit_on(world, "child", first, {"c.py": "c = 1\n"}, "child")
    _publish(world, 1, parent)
    _publish(world, 2, child)
    trial = world.desk.trial([(1, parent), (2, child)])
    assert [e.number for e in trial.entries] == [1]
    assert trial.dropped[0][0] == 2 and "p.py" in trial.dropped[0][1]
    _green(world, trial)
    result = world.desk.land(trial)
    assert result.tree_matches is True


def test_unrelated_prs_land_with_one_single_parent_commit_each(world):
    a = world.open_pr(1, {"a.py": "a = 1\n"})
    b = world.open_pr(2, {"b.py": "b = 1\n"})
    trial = world.desk.trial([(1, a), (2, b)])
    assert [e.number for e in trial.entries] == [1, 2]
    commits = git(
        world.origin, "rev-list", "--parents", f"{trial.base}..{trial.trial_sha}"
    ).splitlines()
    assert len(commits) == 2
    assert all(len(line.split()) == 2 for line in commits)
    _green(world, trial)
    assert world.desk.land(trial).tree_matches is True
