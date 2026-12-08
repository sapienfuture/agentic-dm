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
    "gh pr merge 12 --squash",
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
