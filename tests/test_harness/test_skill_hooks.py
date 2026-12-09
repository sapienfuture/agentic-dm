"""Tests for the skill reminder and skill guard hooks (no Neo4j)."""

import importlib.util
import json
import re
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


reminder = _load("skill_reminder")
guard = _load("skill_guard")


def _run(script, stdin):
    return subprocess.run(
        [sys.executable, str(HOOKS / script)], input=stdin, capture_output=True, text=True
    )


def _skill_call(name, key="skill"):
    return json.dumps({"tool_name": "Skill", "tool_input": {key: name}})


# --- reminder ---


@pytest.mark.parametrize("stdin", ["", "not json", "{}", '{"prompt": "hi"}'])
def test_reminder_exits_zero_with_valid_json(stdin):
    r = _run("skill_reminder.py", stdin)
    assert r.returncode == 0
    out = json.loads(r.stdout)
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "UserPromptSubmit"
    assert 0 < len(spec["additionalContext"]) < 10_000


def test_reminder_is_short():
    assert len(reminder.REMINDER.splitlines()) <= 12


def test_every_skill_the_reminder_names_exists():
    named = set(re.findall(r"\b(?:dm-[a-z-]+|[a-z]+(?:-[a-z]+)+-(?:development|check|recovery))\b",
                           reminder.REMINDER))
    named |= {"work-issue"}
    assert "test-driven-development" in named
    for name in named:
        in_repo = (ROOT / ".claude/skills" / name / "SKILL.md").is_file()
        assert in_repo or name in reminder.ACCOUNT_SKILLS, name


def test_reminder_tells_agent_not_to_use_other_projects_skills():
    assert "never another project" in reminder.REMINDER


def test_settings_wires_both_hooks():
    hooks = json.loads((ROOT / ".claude/settings.json").read_text())["hooks"]
    pre = [(e["matcher"], h["command"]) for e in hooks["PreToolUse"] for h in e["hooks"]]
    assert any(m == "Skill" and "skill_guard.py" in c for m, c in pre)
    assert any(m == "Bash" and "protected_actions.py" in c for m, c in pre)
    ups = [h["command"] for e in hooks["UserPromptSubmit"] for h in e["hooks"]]
    assert any("skill_reminder.py" in c for c in ups)
    assert "Stop" in hooks
    for f in ("skill_guard.py", "skill_reminder.py"):
        assert (HOOKS / f).is_file()


# --- guard ---


@pytest.mark.parametrize(
    "name,replacement",
    [
        ("deeper-prompt", "dm-deeper-prompt"),
        ("anthropic-skills:office-hours", "dm-office-hours"),
        ("close-out", "dm-close-out"),
        ("design-review", "dm-design-review"),
    ],
)
def test_guard_blocks_other_projects_skill_and_names_replacement(name, replacement):
    r = _run("skill_guard.py", _skill_call(name))
    assert r.returncode == 2
    assert "Blocked by .claude/hooks/skill_guard.py" in r.stderr
    assert replacement in r.stderr


def test_guard_accepts_name_key():
    assert _run("skill_guard.py", _skill_call("land", key="name")).returncode == 2


@pytest.mark.parametrize("name", ["device-check", "ota-release", "stripe-best-practices"])
def test_guard_says_no_equivalent(name):
    r = _run("skill_guard.py", _skill_call(name))
    assert r.returncode == 2
    assert "no equivalent in this fork" in r.stderr


@pytest.mark.parametrize(
    "name", ["dm-office-hours", "test-driven-development", "pdf", "anthropic-skills:pdf"]
)
def test_guard_allows_everything_else(name):
    assert _run("skill_guard.py", _skill_call(name)).returncode == 0


@pytest.mark.parametrize(
    "stdin",
    ["", "garbage", "{}", json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}),
     json.dumps({"tool_name": "Bash", "tool_input": {"skill": "deeper-prompt"}})],
)
def test_guard_ignores_bad_input_and_other_tools(stdin):
    assert _run("skill_guard.py", stdin).returncode == 0


def test_guard_allows_a_listed_name_when_fork_has_its_own(tmp_path):
    (tmp_path / "land").mkdir()
    (tmp_path / "land" / "SKILL.md").write_text("x")
    assert guard.check("land", skills_dir=tmp_path) is None
    assert "dm-land" in guard.check("land", skills_dir=tmp_path / "empty")


def test_guard_never_blocks_the_forks_own_skills():
    for d in (ROOT / ".claude/skills").iterdir():
        if d.is_dir():
            assert guard.check(d.name) is None, d.name
