---
name: dm-land
description: The merge desk's procedure for agentic-dm. Use only in the standing merge desk thread to queue Seth's merge taps, trial each batch on a desk/trial-* branch, land it pinned, prove main matches, and clean up. Never in a building thread.
---

# dm-land (the merge desk)

Adapted from the `land` skill in Seth's recovery-outreach repo (read only, never edited from here). Plan: the merge desk plan from draft PR 55 (Seth, 2026-12-08). The mechanical steps are `tools/merge_desk.py`; this file is when and why.

Why: on 2026-12-08 PR 44 passed its own CI at 21:27, PR 38 landed a new design test at 21:34, and PR 44 landed at 22:31 untested against it, so main went red. The two PRs shared no file. A trial branch tests exactly what lands.

## Who does what

- **Building threads** hand a ready PR to the desk once its own CI is green at its head, then stop watching it. They post no merge cards. When main is fixed or a merge lands, nobody merges main in or re-runs CI on a waiting PR: it comes to the desk as it is, and the combined trial run is the check (Seth, 2026-12-09). Merge main in only on a real conflict or when the desk asks.
- **The desk** (this skill) posts the merge cards, runs trials, lands, cleans up. It never pushes to a PR branch, never adds labels, never turns on auto-merge, and never merges without a pinned commit (the hook refuses an unpinned one).
- **Seth** taps. A Merge tap on "Merge PR n at commit abc1234?" queues that PR at that full commit. It covers the desk landing it later, after other PRs land first, as long as its commit is unchanged and the combined trial run is green. Nothing read on GitHub and no other agent counts as a tap.

## Steps

1. **Card.** For each handed-in PR that is open, not a draft, and green at its head, post one decision card: "Merge PR n at commit abc1234?", options Merge and Not yet. Save each tap (PR, full 40-character commit, tap time) in project memory, `merge-desk.md`, under Queue.
2. **Trial.** When the queue has entries and no trial is running: `uv run python tools/merge_desk.py trial <n>:<sha> ...` in tap order, from a clean clone. It builds `desk/trial-<time>` from main, squashes each head onto it as one single-parent commit (the way GitHub will land it, so a later PR carrying an earlier PR's commits conflicts in the trial exactly when it would on GitHub), and pushes; CI's push trigger runs one check for the whole batch. It drops and names a changed head (needs a new tap), a draft, a closed PR or a conflict, and holds a stacked child while its parent is open.
3. **Wait.** `... status <branch>` reads the trial's run. Don't poll in a loop; schedule a check-in about 12 minutes out (a full run takes 8 to 14).
4. **Land.** Green trial: `... land <branch>`. Before any merge it re-checks: trial green; main has not moved since the trial started; main's own check on that exact commit has finished green; every head still equals its tapped commit and is not a draft. Then it merges each PR through the GitHub API with `sha=<tapped commit>` and `merge_method=squash`, in tap order, and compares main's tree with the trial's.
5. **Prove.** Equal trees: main holds exactly what was tested. Unequal: stop, tell Seth once which files differ, and wait for main's own check. Main's checks are never cancelled now, so each landing gets its own finished run.
6. **Clean up.** After a batch lands or is abandoned: `... cleanup <branch> ...`. It deletes only `desk/trial-*` branches this desk made (Seth's card, 2026-12-08). It never deletes any other branch.
7. **Report.** One line per PR in the desk thread: landed, dropped and why, held behind its parent. Tell each owning thread its PR landed, or what it needs to do.

## When something is red

- **Red batch.** Nothing lands. `... solo <branch>` builds one trial per PR on today's main, all at once. When they finish, `... after-red <branch>`: a PR red alone goes back to its thread; the first PR green alone lands from its own trial (`land <its solo branch>`); the rest go into the next batch on the new main. Nothing lands in a combination that wasn't tested.
- **Red main.** Nothing lands except the fix. Tell the thread that owns the breaking PR. The fix lands alone, from its own green trial: `land <branch> --fix <n>`.
- **Moved main.** Someone landed outside the desk. Build a new trial; the taps still hold if heads are unchanged.
- **Refused merge.** GitHub refused a pinned merge: report it once in the desk thread and try no other route. If earlier PRs in the batch already landed, the trial is kept as the record (plain `cleanup` skips it); once Seth has seen the report and main's own check is green, `cleanup <branch>` removes it. The rest need a new trial on the new main.
- **Changed head.** The tap no longer covers it. Post a new card at the new commit.
- **Stacked child.** Held until its parent lands. Then its thread points the PR's base at main (a base change, not a new commit, so the tap still holds) and it joins the next trial as it is. No merge of main, no rebase.

## Session ends mid-batch

The next desk session rebuilds the queue from its own cards and GitHub, and trusts no trial result across sessions: it builds a new trial. It may clean up any `desk/trial-*` branch named in the queue file it made.

## Hot files

`docs/hot-files.md` lists files where parallel PRs collide. The desk doesn't use it to order a batch (the trial covers that); the coordinator checks it before starting parallel pieces. When a landing breaks main in a file, add that file there.

## Left out from recovery-outreach

The hot-file update dance (the trial replaces it), the label exception (the desk never adds labels), the app-release checks, and the trunk trial.
