---
name: work-issue
description: The whole agent loop on one GitHub issue. Seth runs /work-issue [#n]: restate the spec, build it test-first, get a skeptic review, pass the checks, and open a draft PR.
disable-model-invocation: true
---

# /work-issue [#n]

One issue, one draft PR. Protected actions are never taken here, only listed under "Waiting on a go" (AGENTS.md › Protected actions).

Adapted from the work-issue skill in Seth's recovery-outreach repo, rewritten for agentic-dm. The repo's other skills carry MIT attribution to addyosmani/agent-skills (see `../LICENSE-agent-skills.txt`).

**Model.** Opus plans, Sonnet builds. A build bigger than a one-line fix goes to an Opus-planned brief first; the builder runs on Sonnet.

Use `gh api` (REST) for GitHub in a cloud session; `gh pr` porcelain and GraphQL are refused.

## 1. Pick

- **With `#n`:** use that issue. If it needs a decision from Seth, stop and say what.
- **Without:** take the oldest open issue with a stated "Done when" that has no open PR referencing it. Name it and why, in one line.

## 2. Spec

Restate the issue's **Done when** and **Verify by**; if missing, work them out and add them to the issue. Note any step that would be a protected action. If the change is bigger than a one-line fix and has no approved plan (`docs/plans/`), offer `/dm-office-hours` in one line first.

## 3. Build

- Branch `claude/<n>-<short-slug>` cut from the latest `origin/main`, or this session's designated branch. If the issue or brief names a green, unmerged parent PR, branch from the parent instead; when it lands, point the PR's base at main and hand it to the desk as it is (no merge of main). Never rebase or force-push a pushed branch.
- Behavior change or bug: `test-driven-development`, failing test first.
- Broken and unexplained: `debugging-and-error-recovery`.
- Keep to the issue. Note anything else as a follow-up; don't fix it here.

## 4. Review

If the change touches rules quoting, the DM agent, `backend/player/`, access or protected actions, use `doubt-driven-development` (the `skeptic` agent). Otherwise run it if unsure.

## 5. Check

- Backend: `docker compose up -d neo4j-test`, then the tests for what you touched (`uv run pytest -q tests/<area>`), `uv run ruff check`, and `uv run pytest -q tests/test_guards -m "not ci_only"`. CI runs the rest.
- Web (in `web/`): `npx next typegen && npx tsc --noEmit`, `npx eslint src --max-warnings 0`, vitest on the touched files.
- Retrieval, rules or DM agent changed: `rules-eval-check`.
- Added or changed a guard (a refusal, a grant clause, a sign-in branch, "waits for an OK"): `mutation-check`, and list it in `tools/mutation/guards.yaml`.
- Then check the diff with `constraint-driven-development`.

## 6. Draft PR

- Push, open a **draft** PR whose body has: What changed, How it was verified (commands and output, the red and green test runs, the eval before and after), the targeted local checks you ran, the CI result and commit sha, "Waiting on a go", Follow-ups. Start with the project's PR attribution lines.
- CI is the gate (Seth, 2026-12-08): it runs the full suite on every PR. Run targeted checks locally, mark ready, and call the piece done only when CI is green on its head.
- Never merge, auto-merge, add labels or push to main. The merge desk lands PRs (`dm-land`): once CI is green at your head and the PR is ready, tell the desk thread and stop watching. Post no merge card of your own.
- Don't merge main into your branch or re-run CI after another PR lands or main is fixed; the desk's trial tests the combination. Merge main in only on a conflict or when the desk asks (never a rebase).
- Sort follow-ups: bugs, roadmap items and decisions go to Seth; the rest go on the Parked list.
- End with one short plain-English message to Seth, no code: the PR link, any decision cards needed, and what's waiting on him.
