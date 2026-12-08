# Claude Code hooks

- `protected_actions.py` (PreToolUse, Bash): blocks reading `.env*` and service-account JSON,
  pushes to main, force-pushes, auto-merge, PR labels, `git add` of `data/`, and
  `ingest_canon` without `--estimate`. The hook only reads `DM_COST_OK`; set it yourself
  after approving a cost estimate. It never sets it.
- `stop_checks.py` (Stop): ruff on changed `.py` files, tsc + eslint when `web/src` changed.
  Blocks only on failure.
- `skill_reminder.py` (UserPromptSubmit): adds a short skill list to every message. Never
  blocks; exits 0 even on bad input.
- `skill_guard.py` (PreToolUse, Skill): refuses recovery-outreach's skills (such as
  `deeper-prompt`) and names the `dm-` skill to use. Skills the fork carries itself pass.

Tests: `uv run pytest tests/test_harness` (no Neo4j needed).
