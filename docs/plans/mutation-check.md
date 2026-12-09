# Plan: mutation checks for the guards

**2026-12-08.** Goal: prove that the tests behind the player-visibility rules, the sign-in gate and the "death waits for Seth's OK" rule would fail if any one of those guards were deleted, and keep proving it.

Status: built in PR 60 (48 guards, all killed in CI). Deeper prompt: ran (automatic, in the thread "Add mutation checks for guards"). Doc: https://claude.ai/artifact/DME4JWnUbrNU4pFT1Rc1Zq

## Locked decisions (Seth, 2026-12-08)

- Do all nine parked workflow items now; this plan owns mutation-check.
- Where it runs: CI, only on PRs that change a guarded file (Seth's card, 22:42). How it's built: port it as a small Python checker (Seth's card, 22:43).

## Chosen approach and why

Port recovery-outreach's `mutation-check` as a small Python checker for the fork's backend. You name a source file, the exact guard text (or a line range), and the test files that cover it. The checker copies the repo's tracked files to a scratch folder, removes the guard there, runs only those test files against the test Neo4j (port 7688), and reports each guard as **KILLED** (tests failed: good), **SURVIVED** (tests still passed: add a test) or **INVALID** (the removal broke the Python syntax, so the run says nothing). The repo is never written.

Two safety checks come first, before any guard is reported:

1. **Baseline:** the named tests must pass on the unchanged scratch copy.
2. **Sanity:** the tests must fail against a blanked copy of the source. If they still pass, the checker stops with "can't see its own mutations". This matters more here than in recovery-outreach: the fork's backend is installed into the virtual environment, so a careless run would import the real files and call every guard falsely SURVIVED. The checker also confirms `backend` loads from the scratch folder.

A list of guards, `tools/mutation/guards.yaml`, holds each target guard with its source file and test files. A new CI job runs that list only on pull requests that change a file named in it, so every other PR's CI time is unchanged.

Rejected: **mutmut** (changes every line automatically; hours per file with the real Neo4j, and a new dependency). **Skill only, no script** (no sanity check, and it relies on a builder restoring a deleted guard by hand).

## Start from

- recovery-outreach `.claude/skills/mutation-check/SKILL.md` and `scripts/mutation-check.mjs` (read-only source; copy the shape, never edit those files)
- Player visibility: `backend/player/reader.py` (`is_dm_chair` branches in `entity_for` and `section_for`, `may_see`, `visible_ids`, `revealed`, `conceal`), `backend/player/retrieval.py` (answers limited to what a player was shown); tests in `tests/test_player/`
- Sign-in gate: `backend/api/auth.py` (`gated` and its fail-closed branches, `require_reader`'s two 401s, `ReaderGate`); tests in `tests/test_api/test_access.py`, `test_auth.py`, `tests/test_player/test_access_gate.py`, `test_gated_routes.py`
- Death rule: `needs_ok` in `backend/system/thirteenth_age.py` and `backend/system/dnd5e.py`, the proposed-vs-applied branch and `accept` in `backend/campaign/solo_changes.py`, and `waits_for_ok` in `backend/agents/sheet_tool.py`; tests in `tests/test_system/`, `tests/test_campaign/`, `tests/test_agents/test_sheet_tool.py`, `tests/test_api/test_solo_routes.py`

## Done when

- The checker's own tests (in `tests/test_guards/`, no Neo4j) show, on a small made-up module: a tested guard KILLED, an untested guard SURVIVED, a syntax-breaking removal INVALID, a red baseline refused, and a test that never loads the copy refused by the sanity step. Each test failed before the checker existed.
- Every guard in the three targets is listed in `guards.yaml` and the checker reports it KILLED. Each guard that survived the first run gets a new test that fails against the mutated copy, shown in the PR body, before it is listed.
- The new CI job is green, skips (in seconds) on a PR that touches none of the listed files, and fails on a planted survivor (shown once in the PR body).
- CI's backend job time is unchanged; the PR body gives the new job's runtime.
- The PR body pastes the checker's summary line (for example `31 killed, 0 survived`) and names each guard.

All of this proof comes from CI and local test runs; nothing needs Seth's books.

## Game system

The death rule is checked in both system modules (13th Age 2e first, D&D 5e second). The checker itself names no game system.

## Time box

Not an experiment. One hard stop: if a guard can't be killed without changing the guard's own code (for example an unreachable defence in depth), the builder stops on that guard and lists it in the PR body with why, instead of changing access code.

## Wrong if

- The sanity run passes (the checker is reading the real files).
- A guard is reported KILLED only because the test run crashed or timed out for an unrelated reason (the report shows the failing test names so this can be checked).
- Any PR that touches none of the listed files gets slower.
- A guard is quietly removed from `guards.yaml` to get green (the list is shrink-only, like the other baselines in `CONSTRAINTS.md`).

## Steps that need a go

- Merge of the plan PR and of the build PR: Seth's word for that PR at its current head, CI green.
- None of the others: no paid run, no deploy, no data deleted. The build adds tests around the sign-in gate but does not change sign-in or access rules; any change to that code is out of scope and would come back to Seth on a card.

## Design map

Touches N5 (who sees what), N8 (game system) and N2/N3 (solo sheet changes) only through new tests. The checker lives in `tools/`, outside the backend areas, and imports none of them. **No new link.**

## Files

- `tools/mutation/mutation_check.py`
- `tools/mutation/guards.yaml`
- `tests/test_guards/test_mutation_check.py`
- `.claude/skills/mutation-check/SKILL.md`
- `.github/workflows/ci.yml`
- `CONSTRAINTS.md`
- `.claude/skills/work-issue/SKILL.md`
- `.github/pull_request_template.md`
- new or extended tests under `tests/test_player/`, `tests/test_api/`, `tests/test_system/`, `tests/test_campaign/`, `tests/test_agents/` (only for guards that survive)
- `docs/plans/mutation-check.md` (this plan)

## Assumptions and open questions

- The repo skill is named `mutation-check`, matching the fork's other repo skills (`test-driven-development`, `rules-eval-check`); it lives in the fork, so it doesn't clash with recovery-outreach's copy.
- One PR for the whole build, planned here on Opus; the build is judgment-heavy (finding the real guards and writing tests that fail against each), so it runs on Opus too.
- The builder skill (`work-issue`) and the PR template will point at mutation-check for any PR that adds or changes a guard; that wording is word-neutral in AGENTS.md (684 of 685 words).
- Runs are serial against one test Neo4j: never two checks, or a check and the suite, at once.
- Parked: a whole-codebase mutation sweep (mutmut-style).
