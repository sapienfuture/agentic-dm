# Plan: the desk's trial lands each PR the way GitHub squashes it

Date: 2026-12-09. Thread "Plan a merge desk". Seth chose "Fix it now" by card (via the coordinator). Deeper prompt: ran (automatic mode).

Goal: a desk trial goes red, or drops the PR, whenever GitHub's squash merge would conflict; no more green trials whose landings conflict.

## What the evidence shows
- `tools/merge_desk.py` `_merge_into_trial` builds the trial with `git merge --no-ff <head>` per PR. That keeps each PR's own commits in the trial's history.
- GitHub squash-merges: each landing is one new commit, and the PR's commits never reach main. So for the next PR, GitHub's merge base is older than the trial's.
- When a later PR carries an earlier PR's commits (stacked, or branched from it) and the earlier PR changed again after that, the trial merges clean (git sees the shared commits as done) but GitHub's squash conflicts. Tonight: PRs 60, 65 and 97 after 54, 42 and 58 were squashed.
- The test fake (`FakeGitHub.merge`) already squashes with `git merge --squash`, so a test can show the gap on real trees.

## Chosen approach
Build the trial from squashes: for each PR in tap order, `git merge --squash <head>` onto the trial and commit it as one single-parent commit ("<branch>: PR n at <sha>"). The trial's history then matches what main will look like, so the next PR's merge base is the same one GitHub uses. A conflict drops and names the PR, as today. Solo trials after a red batch use the same path. The tree check after landing stays and now compares like with like.

Rejected:
- A separate `git merge-tree` check against a squashed copy: two code paths that can disagree, for the same result.
- Asking threads to merge main in after each parent lands: against Seth's 2026-12-09 rule.

## Start from
`tools/merge_desk.py` (`_merge_into_trial`, `trial`, `solo`), `tests/test_guards/test_merge_desk.py` (`FakeGitHub`, the `world` fixture), `.claude/skills/dm-land/SKILL.md` step 2.

## Done when
- New test fails on today's code, then passes: parent PR with two commits (the second changes a line again), child PR branched from the first commit and carrying it; tapped parent then child. Today the trial merges both clean and landing the child conflicts. After: the trial drops the child and names the conflicting file, and the parent still lands with trees matching.
- A second new test: two unrelated PRs still trial and land with trees matching (no regression), and the trial has one commit per PR with a single parent.
- All 36 existing desk tests still pass; ruff clean; CI green on head.

## Wrong if
A trial is green and a pinned landing from it then conflicts or leaves main's tree different from the trial's.

## Game system
None. Harness work.

## Steps that need a go
None beyond Seth's Build now. Landing goes through the desk on his tap.

## Design map
No new link. `tools/` sits outside the `backend/` areas the map owns.

## Files
- `tools/merge_desk.py`
- `tests/test_guards/test_merge_desk.py`
- `.claude/skills/dm-land/SKILL.md`
- `docs/plans/desk-squash-trial.md`

## Assumptions and open questions
- A stacked child whose base now points at main and whose parent's final version matches the copy it carries still trials clean, as GitHub would.
- Conflicts dropped this way go back to the owning thread, which merges main in to resolve (the rule allows it on a real conflict).
