#!/usr/bin/env python3
"""PreToolUse hook for the Skill tool: refuse recovery-outreach's skills in this fork.

Reads the hook payload (JSON) on stdin. Exit 2 with a reason on stderr blocks the
call; exit 0 allows it. Any plugin prefix ("anthropic-skills:") is stripped first.
A listed name is allowed once the fork has its own .claude/skills/<name>/SKILL.md.
`check(name)` is the testable core.
"""

import json
import sys
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"

REPLACEMENTS = {
    "deeper-prompt": "dm-deeper-prompt",
    "office-hours": "dm-office-hours",
    "interview-me": "dm-interview-me",
    "strategy": "dm-strategy",
    "close-out": "dm-close-out",
    "orchestrate": "dm-orchestrate",
    "land": "dm-land",
    "design-review": "dm-design-review",
    "device-check": None,
    "migration": None,
    "ota-release": None,
    "preview-ota": None,
    "testers-ota": None,
    "version-bump": None,
    "stripe-best-practices": None,
}


def check(name, skills_dir=SKILLS_DIR):
    """Return a reason string if the skill must be blocked, else None."""
    bare = str(name).rsplit(":", 1)[-1].strip()
    if bare not in REPLACEMENTS or (Path(skills_dir) / bare / "SKILL.md").is_file():
        return None
    replacement = REPLACEMENTS[bare]
    if replacement:
        return f"'{bare}' is recovery-outreach's skill; use {replacement} in this fork"
    return f"'{bare}' is recovery-outreach's skill; there is no equivalent in this fork"


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    if not isinstance(payload, dict) or payload.get("tool_name") != "Skill":
        return 0
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    # The input key is "skill" in current Claude Code; tolerate "name" too.
    name = tool_input.get("skill") or tool_input.get("name")
    reason = check(name) if name else None
    if reason:
        print(f"Blocked by .claude/hooks/skill_guard.py: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
