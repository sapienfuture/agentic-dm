"""Codex's copy of the skills (.agents/) stays loadable and points at real files.

Codex reads skills from .agents/skills/<name>/SKILL.md with `name` and
`description` frontmatter, and AGENTS.md points it at .agents/codex.md. A stale
path there sends Codex to a file that isn't in the repo. No Neo4j needed.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = ROOT / ".agents"
SKILLS = sorted((AGENTS_DIR / "skills").glob("*/SKILL.md"))
PATH_RE = re.compile(
    r"`((?:backend|web|tests|evals|docs|scripts|tools|\.claude|\.agents|\.github)/[^\s`<>*]*|"
    r"(?:AGENTS|CONSTRAINTS)\.md)`"
)
# Placeholders inside examples, not real files.
EXAMPLES = {"docs/plans/<topic>.md", "docs/<topic>.md", ".claude/skills/<name>/SKILL.md",
            ".agents/skills/<name>/SKILL.md"}


def test_agents_md_points_codex_at_its_guide():
    assert "`.agents/codex.md`" in (ROOT / "AGENTS.md").read_text()
    assert (AGENTS_DIR / "codex.md").is_file()


def test_every_codex_skill_has_frontmatter_matching_its_folder():
    assert SKILLS, "no Codex skills under .agents/skills"
    for f in SKILLS:
        head = f.read_text().split("---")[1]
        name = re.search(r"^name: (.+)$", head, re.M)
        desc = re.search(r"^description: (.+)$", head, re.M)
        assert name and name.group(1).strip() == f.parent.name, f
        assert desc and desc.group(1).strip(), f


def test_every_repo_skill_but_the_merge_desk_has_a_codex_pointer():
    repo = {p.parent.name for p in (ROOT / ".claude/skills").glob("*/SKILL.md")}
    codex = {p.parent.name for p in SKILLS}
    assert repo - {"dm-land"} <= codex
    assert "dm-land" not in codex  # Codex never merges


def test_named_paths_exist():
    missing = []
    for f in [AGENTS_DIR / "codex.md", *SKILLS]:
        for raw in PATH_RE.findall(f.read_text()):
            if raw in EXAMPLES:
                continue
            if not (ROOT / raw.rstrip("/")).exists():
                missing.append(f"{f.relative_to(ROOT)}: {raw}")
    assert not missing, missing
