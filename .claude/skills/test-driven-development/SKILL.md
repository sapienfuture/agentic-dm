---
name: test-driven-development
description: Red-green-refactor for agentic-dm. Use when fixing a bug, adding logic, changing behavior, or when an issue says "add tests". Writes a behavior test that fails on the current code first, with pytest (backend) or vitest (web).
---

# Test-driven development (agentic-dm)

Adapted from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) `skills/test-driven-development` at commit `301b02b` (MIT, © 2025 Addy Osmani; see `../LICENSE-agent-skills.txt`). Rewritten for agentic-dm.

## The stack here

- **Backend:** pytest, run as `uv run pytest -q`. One file: `uv run pytest tests/test_canon/test_constraints.py -q`. Tests live under `tests/`, one folder per area (`test_agents`, `test_canon`, `test_player`, ...).
- **Real Neo4j, never mocks.** Start the test instance with `docker compose up -d neo4j-test` (bolt://localhost:7688; `tests/conftest.py` sets this). Never point a test at the development database on 7687: it holds Seth's campaigns and harvested books.
- **`corpus` tests** read the ingested books and skip when there are none (and always in CI). Run them locally when you touch canon or rules code: `uv run pytest -m corpus -q`.
- Never run two suites against one test Neo4j at once (fixtures clash).
- In a cloud session, pull the Neo4j image from mirror.gcr.io and use the offline tiktoken file.
- **Web:** vitest, run from `web/` as `npx vitest run` (config: `web/vitest.config.ts`).

## The cycle

1. **Red.** Write the test for the behavior the issue's "Done when" names. Run it and watch it fail for the right reason. A test that passes first time proves nothing.
2. **Green.** Make the smallest change that passes.
3. **Refactor** with the test green, then run the whole area's tests for regressions.

For a bug, reproduce it as a failing test first. In the PR, show the red run (command and output) and the green run.

## Behavior tests, not source locks

- Assert what the code does, not how it's spelled. Call it and check the result.
- Rules answers: assert the quoted passage is a verbatim slice of section text, never model prose. Eval gold and test fixtures hold section ids, never book text (the repo is public).
- Prefer the real Neo4j to a mock. Mock only the model API edge.
- Name tests after the behavior.

## Never

- Skip, xfail, `.only`, delete or weaken a test to get green (see `constraint-driven-development`).
- Commit book text, harvests or anything under `data/` as a fixture.
- Claim "tests pass" without the command and its output.
- Re-run a suite on unchanged code for reassurance.

## Done when

- [ ] Every new behavior has a test that failed before the change.
- [ ] `uv run pytest -q`, `uv run ruff check` pass; for web changes `npx vitest run`, `npx next typegen && npx tsc --noEmit` and `npx eslint src --max-warnings 0` pass.
- [ ] The PR's "How it was verified" shows the red and green runs.
