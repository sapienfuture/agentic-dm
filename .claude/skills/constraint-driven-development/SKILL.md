---
name: constraint-driven-development
description: Keeps this repo's quality bar from being quietly lowered. Use before opening a PR, when a check is red and the tempting fix is to skip, suppress or delete it, when a test changes alongside the code it covers, or when asked to set or change a threshold. CONSTRAINTS.md is the contract.
---

# Constraint-driven development (agentic-dm)

Adapted from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) `skills/constraint-driven-development` at commit `301b02b` (MIT, © 2025 Addy Osmani; see `../LICENSE-agent-skills.txt`). Rewritten for agentic-dm. The upstream interview and web-performance parts are cut. This repo's bar lives in `CONSTRAINTS.md` (ruff errors at 0, per-file ignores, skips/xfails, `noqa`, `eslint-disable` counts). CI enforces part of it with `scripts/check_no_weakening.py`.

## Why this matters here

When an agent writes the code and the tests, "green" only means something if the agent can't lower the bar to get there.

## Before you push

Read `CONSTRAINTS.md`, then run the same gate CI runs, and check your own diff:

```bash
python scripts/check_no_weakening.py origin/main HEAD
git diff origin/main...HEAD -- . ':!CONSTRAINTS.md' | grep -nE '^\+.*(# noqa|eslint-disable|@ts-(ignore|expect-error|nocheck)|pytest\.mark\.(skip|xfail)|pytest\.skip\(|\.(skip|only|todo)\()'
git diff --name-status origin/main...HEAD | grep -E '^D.*(test_.*\.py|\.test\.tsx?)'
```

Any hit, or a gate failure, is a weakening. The gate checks the diff only; a loosened ruff, tsc or eslint config (rule selection, ignores, `--max-warnings`) is on you and the reviewer. Do one of these:

1. **Fix the code** so the check passes as it stands. This is the default.
2. **Fix the test** when it is genuinely wrong. Say in the PR what was wrong, and make the replacement at least as strong.
3. **Ask Seth** on a decision card, naming each finding and the reason. Never wait on a label and never add one.

## Red flags

- A test and the code it covers both change, and the assertions got fewer or looser.
- "The test was flaky, so I skipped it."
- A threshold or baseline number went the wrong way.
- A new `noqa` or `eslint-disable` to quiet a warning instead of fixing it.
- A stub (`return None`, `TODO`) presented as done.
- A rules-eval number that dropped with no stated reason (see `rules-eval-check`).

## Changing the bar

A number in `CONSTRAINTS.md` goes up or down only with Seth's go. Ratchet freely in the good direction: when a baseline improves, update the table in the same PR so it can't creep back.
