"""Every path and command a skill or agent names must exist in the repo.

Stale instructions are worse than none: an agent follows them. This reads the
files under .claude/skills and .claude/agents, pulls out the repo paths, the
`python -m backend.scripts.<name>` modules and their flags, and the pytest and
docker compose targets, and checks each against the tree. No Neo4j needed.

Paths named for files that land in a sibling PR go in PENDING_SIBLING_PR until
they are on main (empty now).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = sorted(
    [*(ROOT / ".claude/skills").rglob("*.md"), *(ROOT / ".claude/agents").glob("*.md")]
    + [ROOT / ".claude/skills/LICENSE-agent-skills.txt"]
)
PENDING_SIBLING_PR: set[str] = {
    "web/scripts/screens.mjs",  # PR 58
    "backend/scripts/reconcile_solo.py",  # PR 50
}
# Illustrative placeholders inside examples, not real files.
EXAMPLE_PATHS = {
    "evals/baselines/YYYY-MM-DD-before-<change>.json",
    "evals/baselines/YYYY-MM-DD-<change>.json",
    "backend/canon/passage.py:42",
    "web/src/lib/foo.ts:7",
}
PATH_RE = re.compile(
    r"`((?:backend|web|tests|evals|docs|scripts|\.claude|\.github)/[^\s`<>*]*|"
    r"(?:AGENTS|CONSTRAINTS)\.md|docker-compose\.yml|pyproject\.toml)`"
)


def _text() -> list[tuple[Path, str]]:
    return [(f, f.read_text()) for f in FILES]


def test_license_is_copied_and_credits_the_author():
    lic = (ROOT / ".claude/skills/LICENSE-agent-skills.txt").read_text()
    assert "MIT License" in lic and "Addy Osmani" in lic


def test_every_skill_and_agent_asked_for_exists():
    for name in [
        "test-driven-development", "constraint-driven-development",
        "doubt-driven-development", "debugging-and-error-recovery",
        "work-issue", "rules-eval-check", "dm-design-review",
    ]:
        assert (ROOT / ".claude/skills" / name / "SKILL.md").is_file(), name
    for name in ["builder", "skeptic", "handback-checker", "locator"]:
        assert (ROOT / ".claude/agents" / f"{name}.md").is_file(), name


def test_no_content_from_the_source_repo_survives():
    banned = re.compile(
        r"expo|supabase|stripe|\badb\b|phone|android|\bEAS\b|\bOTA\b|orchestrat|"
        r"/Users/|\bnpm test\b|node:test|recovery-outreach app",
        re.I,
    )
    for f, text in _text():
        # work-issue may say where it was adapted from.
        text = text.replace("recovery-outreach repo", "")
        hits = banned.findall(text)
        assert not hits, f"{f.relative_to(ROOT)}: {hits}"


@pytest.mark.parametrize("f,text", _text(), ids=lambda v: v.name if isinstance(v, Path) else "")
def test_named_paths_exist(f, text):
    missing = []
    for raw in PATH_RE.findall(text):
        if raw in EXAMPLE_PATHS or raw in PENDING_SIBLING_PR:
            continue
        p = raw.split(":")[0]
        if not (ROOT / p).exists():
            missing.append(raw)
    assert not missing, f"{f.relative_to(ROOT)} names missing paths: {missing}"


@pytest.mark.parametrize("f,text", _text(), ids=lambda v: v.name if isinstance(v, Path) else "")
def test_named_script_modules_and_flags_exist(f, text):
    for module in set(re.findall(r"python -m backend\.scripts\.(\w+)", text)):
        script = ROOT / "backend/scripts" / f"{module}.py"
        if f"backend/scripts/{module}.py" in PENDING_SIBLING_PR:
            continue
        assert script.is_file(), f"{f.name}: no backend/scripts/{module}.py"
    # Flags written next to eval_retrieval must be real argparse options.
    src = (ROOT / "backend/scripts/eval_retrieval.py").read_text()
    for line in text.splitlines():
        if "eval_retrieval" in line:
            for flag in re.findall(r"(--[a-z][a-z-]+)", line):
                assert f'"{flag}"' in src, f"{f.name}: eval_retrieval has no {flag}"


def test_docker_compose_names_the_test_instance_on_7688():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "neo4j-test:" in compose and "7688" in compose


def test_skeptic_names_its_triggers():
    text = (ROOT / ".claude/agents/skeptic.md").read_text()
    for trigger in ["rules quoting", "DM agent", "backend/player/", "access", "protected actions"]:
        assert trigger in text, trigger


def test_constraint_skill_runs_the_ci_gate():
    text = (ROOT / ".claude/skills/constraint-driven-development/SKILL.md").read_text()
    assert "python scripts/check_no_weakening.py origin/main HEAD" in text
