#!/usr/bin/env python3
"""UserPromptSubmit hook: attach a short skill reminder to every message.

It only adds context. It never blocks a prompt and exits 0 even on empty or bad
input, so a broken hook can't stop Seth from typing.
Docs: https://code.claude.com/docs/en/hooks (UserPromptSubmit, additionalContext).
"""

import json
import sys

# Account skills (saved in Seth's account, not in .claude/skills/).
ACCOUNT_SKILLS = {
    "dm-deeper-prompt",
    "dm-office-hours",
    "dm-interview-me",
    "dm-architecture-review",
}

REMINDER = "\n".join(
    [
        "Skill check for agentic-dm (AGENTS.md, .claude/skills/):",
        '- Start the reply with the skill in use ("Using: <skill>"), or "No skill".',
        "- Bigger than a one-line fix: dm-deeper-prompt, then dm-office-hours.",
        "- Bug fix or behavior change: test-driven-development (failing test first).",
        "- Something broken and unexplained: debugging-and-error-recovery.",
        "- Retrieval, rules or the DM agent changed: rules-eval-check.",
        "- Rules quoting, the DM agent, player visibility, access or protected actions: "
        "doubt-driven-development.",
        "- Before any PR: constraint-driven-development. Issue to PR: work-issue.",
        "- Use only dm- skills and this repo's skills, never another project's, "
        "even when one shows in the list.",
    ]
)


def output():
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": REMINDER}}
    )


if __name__ == "__main__":
    try:
        sys.stdout.write(output())
    except Exception as exc:  # never block a prompt over a reminder
        sys.stderr.write(f"skill_reminder: {exc}\n")
    sys.exit(0)
