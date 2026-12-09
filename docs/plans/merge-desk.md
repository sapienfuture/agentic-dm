# Plan: a merge desk, dm-land and dm-orchestrate

Date: 2026-12-08. Thread: "Plan a merge desk". Planned through dm-office-hours; Seth tapped "Build now" at 22:45 UTC. Doc copy: https://claude.ai/artifact/URL21SoCyHpApgUSwiPBwP

Deeper prompt: ran (automatic mode).

Goal: Seth's merge taps land safely, in order, with one CI run per batch instead of every open PR re-running each time main moves.

## Locked decisions (Seth, 2026-12-08)

- A desk of our own, not GitHub's merge queue (which needs the fork moved to an organization).
- A merge tap queues one PR at the commit Seth saw. It covers the desk landing that PR later, after other PRs land first, as long as its commit is unchanged and the combined trial run is green.
- Batch whatever is queued into one CI run. If the batch fails, each PR is tried alone to find the culprit.
- A standing desk thread runs merging, using a tested script in the repo for the mechanical steps.
- The desk may delete the `desk/trial-*` branches it made, after their batch lands or is abandoned, and nothing else.
- Fold recovery-outreach's `orchestrate` and `land` skills in as `dm-orchestrate` and `dm-land`. Recovery-outreach's own copies are never edited.
- Premises posted and not disputed: the desk never pushes to a PR branch; main checks are never cancelled; threads stop merging main in except on a conflict or when the desk asks.

## What the evidence shows

- `main` has no branch protection or rulesets, so GitHub never forces a PR to be up to date. Repeat CI runs come from threads merging main in by hand.
- `ci.yml` cancels a running main check when the next push lands (`cancel-in-progress` on `github.ref`). On 2026-12-08 the main checks started 22:29:53, 22:30:00 and 22:31:05 were all cancelled.
- Tonight's break: PR 38 added `tests/test_design/test_system_terms.py` (landed 21:34). PR 44's last CI ran at 21:27, before it. PR 44 landed at 22:31 with new files that test rejects; PR 52 fixed main. No file was shared, so a hot-file list alone could not have caught it.
- The gate (`scripts/check_no_weakening.py`, `approved_at_head`) counts Seth's label only after the PR's head commit. A merge made through GitHub without pushing to the PR branch leaves the head, and the label, alone.
- A full CI run takes 8 to 14 minutes.

## How the desk works

1. **Hand-in.** When a PR is ready and its own CI is green at its head, the owning thread tells the desk thread and stops watching. Threads no longer post merge cards or merge main in after other merges.
2. **The tap.** The desk posts one card per PR in its own thread ("Merge PR n at commit abc1234?", Merge or Not yet). A Merge tap queues the PR and that full commit. The queue lives in project memory.
3. **The trial.** When the queue has entries and no trial is running, the desk builds `desk/trial-<time>` from current main, merges each queued head into it in tap order (`--no-ff`, no rebase), and pushes it. CI runs on that push; one run covers the batch.
4. **Checks before landing.** Main's newest finished check is green; main has not moved since the trial started; each PR's head still equals its tapped commit and is not a draft. A failing PR is dropped and named; a changed head needs a new tap.
5. **Landing.** Each PR is merged through the GitHub API in tap order, every call pinned with `sha=<tapped commit>`. The desk never pushes to a PR branch.
6. **Proof after landing.** The desk compares main's tree with the trial's tree. Equal means main holds exactly what was tested. Not equal: stop, report, wait for main's own check. Main's check is no longer cancelled by the next merge.
7. **Red batch.** Nothing lands. Each PR gets its own trial on main, all at once. A PR red alone goes back to its thread. If every PR is green alone but the batch was red, only the first in tap order lands; the rest join the next batch on the new main. Nothing lands in a combination that wasn't tested.
8. **Red main.** Nothing lands except the fix. The desk tells the thread that owns the breaking PR.
9. **Stacked PRs.** A child is held until its parent lands; then its thread points the PR's base at main and it joins the next trial as it is. No merge of main, no rebase; the commit doesn't change, so the tap still holds (Seth, 2026-12-09: when main is fixed or a merge lands, nobody merges main in or reruns CI on waiting PRs).
10. **Cleanup.** After a batch lands or is abandoned, the desk deletes the `desk/trial-*` branches it made for it, and no other branch.

## dm-land and dm-orchestrate

| Skill | Lives in | Who uses it | Takes from recovery-outreach | Leaves out |
| --- | --- | --- | --- | --- |
| dm-land | `.claude/skills/dm-land/` in the fork | the desk thread | pinned merges only; one finished main check after every landing; main red means nothing lands; a stacked child waits for its parent; a refused merge is reported once, no other route tried | the hot-file update dance (the trial replaces it), the label exception (the desk never adds labels), phone checks, the trunk trial |
| dm-orchestrate | Seth's account skills (the coordinator can't read repo skills) | the coordinator | `docs/hot-files.md` checked before starting parallel pieces, so two pieces never edit one hot file at once; stacked starts; every hand-back checked against git; follow-ups sorted the same day; ready PRs go to the desk, never a thread's own merge card | the daily start-and-handover ritual, the Mac watcher scripts, local slots, phone and app-store steps |

`docs/hot-files.md` starts with: `AGENTS.md` (684 of 685 words), `.github/workflows/ci.yml`, `.claude/settings.json`, the game-system module guarded by `tests/test_design/test_system_terms.py`, and `web/src/lib/api.ts`. A file joins when a landing breaks main there.

## Chosen approach and why

A trial branch per batch, tested by the CI we already have, then pinned merges and a tree comparison. It tests exactly what lands, needs no new outside service, keeps Seth's taps as the only approval, and leaves the label rules untouched because PR branches are never written.

Rejected:

- GitHub's merge queue: needs the fork moved to an organization (Seth chose against).
- Desk merges main into each PR and re-runs its CI: one run per PR per landing, and every push makes the label stale.
- Hot-file updates only, as recovery-outreach's `/land` does: tonight's break shared no file.

## Start from

- `.github/workflows/ci.yml` (triggers, the main-run cancel), `.github/workflows/gate.yml`, `scripts/check_no_weakening.py`.
- `.claude/hooks/protected_actions.py` and `tests/test_harness/test_hooks.py`.
- `.claude/skills/work-issue/SKILL.md`, `.claude/agents/builder.md`, the Merging line in `AGENTS.md`.
- The Actions history for PRs 38 and 44 to 52 on 2026-12-08.
- Recovery-outreach, read only: `.claude/skills/land/SKILL.md`, `.claude/skills/orchestrate/SKILL.md` and `references/batch-merge.md`, `docs/hot-files.md`, `scripts/merge-queue.mjs` and its test.

## Done when

- **Replay, in real CI.** A trial branch built from main as it stood just before PR 44 landed, plus PR 44's head, goes red on `tests/test_design/test_system_terms.py`.
- **Script tests fail first, then pass** (pytest in `tests/test_guards`, a throwaway local git repo, no Neo4j, no network): a changed head drops the PR; a moved main stops landing; every merge call carries the pinned commit; a tree mismatch after landing stops and reports; a red batch whose PRs are each green alone lands only the first; a stacked child is held while its parent is open; cleanup touches only `desk/trial-*` branches the run made.
- **Hook test fails first, then passes:** a merge call through `gh api .../merge` without `sha=` is refused.
- **Main checks run to the end:** two pushes to main in a row both finish (seen on the first desk batch).
- **Fewer runs:** the builder counts CI runs per landed PR for PRs 44 to 52 from the Actions history, cancelled ones included. Target for the first week of desk batches: under 1.5 runs per landed PR.
- CI green on the build PR's head.

## Wrong if

- Anything lands without a tap at its current commit.
- Seth has to re-add approved-by-seth because of the desk.
- Main goes red from a desk batch whose trial was green.
- A thread still merges main in after a landing with no conflict.

## Game system

None. Harness work.

## Steps that need a go

- Every landing: Seth's Merge tap on the desk's card for that PR at that commit.
- Project instructions: the lines on who merges and who watches change. Seth edits them; the build hands him the text.
- Account skill dm-orchestrate: proposed on a save card; only Seth's save adds it.
- Not needed: no paid run, no deploy, no access or sign-in change, no branch protection change, no new outside service.

## Design map

No new link. `docs/design-map.md` owns links between areas under `backend/`; the desk script lives in `tools/`, imports nothing from `backend/`, and nothing in `backend/` imports it.

## Files

- `tools/merge_desk.py`
- `tests/test_guards/test_merge_desk.py`
- `.github/workflows/ci.yml`
- `.claude/hooks/protected_actions.py`
- `tests/test_harness/test_hooks.py`
- `.claude/skills/dm-land/SKILL.md`
- `.claude/skills/work-issue/SKILL.md`
- `.claude/agents/builder.md`
- `docs/hot-files.md`
- `AGENTS.md`

## Build pieces

One PR, Opus builder (merge safety is judgment-heavy), test-first, skeptic review because it touches protected actions. In order: the replay and the CI change; `tools/merge_desk.py` with its tests; the hook; `dm-land`, `docs/hot-files.md` and the thread rule changes. PR 50 also edits `ci.yml` (the rules-eval job, a different region); merge main in if it lands first.

After the PR merges: Seth saves `dm-orchestrate` from a skill card, pastes the new project-instruction lines, and the coordinator starts the standing desk thread.

## Assumptions and open questions

- If a desk session ends mid-batch, the next one rebuilds the queue from its own cards and GitHub; no trial result is trusted across sessions.
- Merge method: squash, matching most recent merges. The tree check covers either method.
- A trial push runs every CI job except the per-PR ones (changed-line coverage, deletion scope), which already ran on each PR.
