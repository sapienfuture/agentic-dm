"""Tests for the Claude Code hooks in .claude/hooks (no Neo4j)."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".claude" / "hooks"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HOOKS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


protected = _load("protected_actions")
stop = _load("stop_checks")

BLOCKED = [
    "cat .env",
    "cat .env.local",
    "head -5 ./web/.env.production",
    "cat keys/my-service-account.json",
    "cp firebase-adminsdk-abc.json /tmp/x",
    "git push origin main",
    "git push origin HEAD:main",
    "git push --force origin feature",
    "git push -f origin feature",
    "git push --force-with-lease",
    "git push origin +feature",
    "gh pr merge 12 --auto --squash",
    "gh api -X PUT repos/a/b/pulls/3/ccr/auto_merge -f merge_method=squash",
    "gh pr edit 12 --add-label bug",
    "gh pr create --label bug --title x",
    "gh api repos/a/b/issues/1/labels -f labels[]=x",
    "git add data/ddb/book.json",
    "git add -A data",
    "git add -f data/x && git commit -m y",
    "uv run python -m backend.scripts.ingest_canon book.pdf",
    "cd x && uv run python -m backend.scripts.ingest_canon --book strahd",
    # Unpinned merges: every merge names the exact commit it lands (merge desk, 2026-12-08).
    "gh api -X PUT repos/a/b/pulls/3/merge -f merge_method=squash",
    "gh api -X PUT repos/a/b/pulls/3/merge -f sha=abc1234 -f merge_method=squash",
    "gh api --method PUT repos/a/b/pulls/3/merge",
    "gh api -XPUT /repos/a/b/pulls/3/merge -F merge_method=squash",
    "gh pr merge 12 --squash",
    "gh pr merge 12 --squash --match-head-commit abc1234",
    "gh api -X PUT 'repos/a/b/pulls/3/merge?x=1'",
    "gh api -X PUT repos/a/b/pulls/3/merge/",
    "gh api -X PUT repos/a/b/pulls/$N/merge -f merge_method=squash",
    "gh api -X PUT 'repos/a/b/pulls/3/merge?sha=0123456789abcdef0123456789abcdef01234567'",
    "gh -R a/b pr merge 12 --squash",
    "gh --repo a/b pr merge 12",
    "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:1}){x}}'",
    "bash -c 'gh pr merge 12'",
    "env gh pr merge 12",
    "/usr/bin/gh pr merge 12",
    "curl -X PUT https://api.github.com/repos/a/b/pulls/3/merge",
    "gh api -X PUT repos/a/b/pulls/3/merge -f sha=abc "
    "-f sha=0123456789abcdef0123456789abcdef01234567",
    "gh api -f 'msg=;' -X PUT repos/o/r/pulls/5/merge",
    "(gh pr merge 5)",
    "git status && (gh pr merge 5)",
    "gh alias set m 'pr merge'",
    "gh api graphql -F query=@q.graphql",
    "gh api graphql --input q.json",
    "gh pr \\\nmerge 5",
    "gh api -X PUT repos/o/r/pulls/5/merge -f sha=0123456789abcdef0123456789abcdef01234567 "
    "--input b.json",
    "wget --method=PUT https://api.github.com/repos/o/r/pulls/5/merge",
    "gh api -X PUT repos/o/r/pulls/5//merge",
    "sh -c \"gh api -X PUT repos/o/r/pulls/5/merge\"",
    "eval gh pr merge 5",
]

ALLOWED = [
    "ls -la",
    "uv run ruff check backend",
    "uv run pytest tests/test_harness -q",
    "git status",
    "git add backend/foo.py tests/test_x.py",
    "git add web/src/app/page.tsx",
    "git push -u origin claude/project-thread-q1z22e",
    "git push origin feature/main-menu",
    "git push origin claude/maintain",
    "cat .env.example",
    "gh pr create --draft --title x --body y",
    "gh pr view 3",
    "gh pr merge 12 --squash --match-head-commit 0123456789abcdef0123456789abcdef01234567",
    "gh api -X PUT repos/a/b/pulls/3/merge -f sha=0123456789abcdef0123456789abcdef01234567 "
    "-f merge_method=squash",
    "gh api repos/a/b/pulls/3/merge",
    "git commit -m 'refuse pulls/3/merge without a sha'",
    "git commit -m 'tests for gh pr merge pin'",
    "git commit -m 'mergePullRequest tests'",
    "gh issue comment 3 --body 'run gh pr merge later'",
    "echo gh pr merge",
    "gh api -X PUT repos/o/r/pulls/5/merge -f commit_message='a; b' "
    "-f sha=0123456789abcdef0123456789abcdef01234567",
    "gh api graphql -f query='{ viewer { login } }'",
    "uv run python -m backend.scripts.ingest_canon --estimate book.pdf",
    "uv run python -m backend.scripts.eval_retrieval --compare a b",
    "git diff -- data.py",
]


@pytest.mark.parametrize("cmd", BLOCKED)
def test_blocked(cmd, monkeypatch):
    monkeypatch.delenv("DM_COST_OK", raising=False)
    assert protected.check(cmd) is not None


@pytest.mark.parametrize("cmd", ALLOWED)
def test_allowed(cmd, monkeypatch):
    monkeypatch.delenv("DM_COST_OK", raising=False)
    assert protected.check(cmd) is None


def test_ingest_allowed_with_cost_ok(monkeypatch):
    monkeypatch.setenv("DM_COST_OK", "1")
    assert protected.check("uv run python -m backend.scripts.ingest_canon b.pdf") is None


def test_cost_ok_does_not_unblock_other_things(monkeypatch):
    monkeypatch.setenv("DM_COST_OK", "1")
    assert protected.check("git push origin main") is not None


def _run_hook(script, payload, cwd=ROOT, env=None):
    return subprocess.run(
        [sys.executable, str(HOOKS / script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
    )


def test_hook_exit_codes():
    def bash(c):
        return {"tool_name": "Bash", "tool_input": {"command": c}}

    bad = _run_hook("protected_actions.py", bash("git push origin main"))
    assert bad.returncode == 2 and bad.stderr.strip()
    ok = _run_hook("protected_actions.py", bash("ls"))
    assert ok.returncode == 0
    other = _run_hook("protected_actions.py", {"tool_name": "Read"})
    assert other.returncode == 0


def test_hook_never_sets_cost_ok():
    src = (HOOKS / "protected_actions.py").read_text()
    assert "environ[" not in src and "putenv" not in src


def _git_repo(tmp_path):
    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    (tmp_path / "ok.py").write_text("x = 1\n")
    git("add", ".")
    git("commit", "-qm", "init")
    return tmp_path


def test_stop_clean_tree_exits_zero(tmp_path):
    repo = _git_repo(tmp_path)
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 0


def test_stop_flags_seeded_ruff_error(tmp_path):
    repo = _git_repo(tmp_path)
    (repo / "bad.py").write_text("import os\n")  # F401 unused import
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 2
    assert "bad.py" in r.stderr


def test_stop_passes_clean_changed_file(tmp_path):
    repo = _git_repo(tmp_path)
    (repo / "good.py").write_text("y = 2\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 0, r.stderr


def test_stop_hook_active_does_not_loop(tmp_path):
    repo = _git_repo(tmp_path)
    (repo / "bad.py").write_text("import os\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": True}, cwd=repo)
    assert r.returncode == 0


def _guard_tests(repo, body, name="test_guard_probe.py"):
    d = repo / "tests" / "test_guards"
    d.mkdir(parents=True)
    (d / name).write_text(body)


FAILING = "def test_probe():\n    assert False, 'probe failed on purpose'\n"
PASSING = "def test_probe():\n    assert True\n"
CI_ONLY_FAILING = (
    "import pytest\n\n\n@pytest.mark.ci_only\ndef test_probe():\n    assert False, 'ci only'\n"
)


def test_stop_runs_the_fast_guard_tier_and_blocks_on_failure(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, FAILING)
    (repo / "good.py").write_text("y = 2\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 2
    assert "guard" in r.stderr.lower() and "probe failed on purpose" in r.stderr


def test_stop_guard_tier_passes_when_guards_pass(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, PASSING)
    (repo / "good.py").write_text("y = 2\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 0, r.stderr


def test_stop_guard_tier_skips_ci_only_tests(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, CI_ONLY_FAILING)
    (repo / "good.py").write_text("y = 2\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 0, r.stderr


def test_stop_guard_tier_runs_when_any_file_changed_not_only_python(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, FAILING)
    (repo / "notes.md").write_text("hello\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 2


def test_stop_guard_tier_does_not_run_on_a_clean_tree(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, FAILING)
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "tests"], cwd=repo, check=True, capture_output=True)
    r = _run_hook("stop_checks.py", {"stop_hook_active": False}, cwd=repo)
    assert r.returncode == 0


def test_stop_guard_failure_does_not_loop_when_stop_hook_active(tmp_path):
    repo = _git_repo(tmp_path)
    _guard_tests(repo, FAILING)
    (repo / "good.py").write_text("y = 2\n")
    r = _run_hook("stop_checks.py", {"stop_hook_active": True}, cwd=repo)
    assert r.returncode == 0
