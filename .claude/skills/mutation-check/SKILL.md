---
name: mutation-check
description: Proves a guard is actually tested. Use before marking a PR ready whenever you added or changed a guard (a permission or visibility check, a sign-in branch, a fail-closed path, "waits for an OK", a status check that raises). Changes each guard in a scratch copy, runs its tests, and reports killed or survived. A survivor means add a test.
---

# Mutation check

Why: a guard no test depends on can be deleted and everything stays green. This asks the test-driven-development question "would the test fail without the code?" of every guard, mechanically. Ported from the mutation-check skill in Seth's recovery-outreach repo, rewritten for Python and pytest.

## When

Before marking a PR ready, for every guard you added or changed: an `if` that refuses, raises or returns early, a grant clause in a player query (`REVEALED`), a sign-in branch in `backend/api/auth.py` or `ReaderGate`, a `needs_ok` rule. Skip prose and styling.

The guards that must stay tested are listed in `tools/mutation/guards.yaml`. Add yours there, so CI keeps proving it.

## How

One guard, by hand (needs the test Neo4j: `docker compose up -d neo4j-test`):

```
uv run python tools/mutation/mutation_check.py \
  --source backend/api/auth.py \
  --test-file tests/test_api/test_auth.py \
  --guard 'if _PRIME_FAILED:' --with 'if False:'
```

- `--guard <text>` must appear exactly once in the source. Without `--with` it is removed, line breaks kept; with `--with` it is replaced (turn a condition to `if False:` or `if True:`, or a grant clause to nothing).
- `--lines a-b` blanks those lines instead. Use it by hand only; the list uses text, which fails loudly when the code moves.
- Repeat `--test-file` for every test file that covers the source.
- The whole list: `uv run python tools/mutation/mutation_check.py --list tools/mutation/guards.yaml`. Add `--changed-since origin/main` to run only the targets a branch touched, as CI does.
- Read-only for the repo: tracked files are copied to a temp folder and pytest runs there, so there is nothing to restore. Runs are serial against one test Neo4j: never two at once, or one beside the suite.

Two checks run before any guard is reported, and either stops the run (exit 2):

- **Baseline:** the tests pass on the unchanged copy. If not, they are already red; fix that first.
- **Sanity:** the source's top package (`backend`) must load from the scratch copy, and the tests must fail on a blanked copy of the source. `backend` is installed into the venv, so a run that imported the real files would call every guard SURVIVED.

## Reading the result

| Result | Meaning | Do |
| --- | --- | --- |
| `KILLED` | The tests failed without the guard; the line names the test that failed. | Check the failing test is about the guard, not an unrelated crash. |
| `SURVIVED` | The tests still passed. No test depends on this guard. | Write a test that fails without it (test-driven-development), run again until it is `KILLED`, then list it. |
| `INVALID` | The change does not parse, or pytest stopped before any test failed. | Pick a longer snippet or a replacement. It says nothing about the tests. |

Exit codes: 0 all killed, 1 a survivor, 2 a usage error, a red baseline, a failed sanity step, or an INVALID.

Don't change guard code in access paths (`backend/api/auth.py`, `backend/player/`) to make a guard killable. A guard you can't kill with a test alone (dead code, an unreachable defence in depth) goes in the PR under "How it was verified", with why. `guards.yaml` only grows (CONSTRAINTS.md): when the guarded code is really gone, move the guard's name under `retired:` with a reason.

## In the PR

Paste the summary line (for example `48 killed, 0 survived`) under "How it was verified", and name each guard you checked. For a guard that survived first, paste the KILLED line naming your new test.

Tests for the checker itself: `uv run pytest -q tests/test_guards/test_mutation_check.py`.
