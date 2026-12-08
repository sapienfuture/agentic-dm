# Open-items sweep (dm-open-items)

Planned 2026-12-08 (Opus) in the project thread "Sweep today's open items". Living doc: https://claude.ai/artifact/C4m1jXz8qvbWUUeEScVNx1. Deeper prompt: ran (automatic).

## Goal

Port recovery-outreach's `open-items` skill as `dm-open-items`. Seth types it after a long stretch of work. It turns scattered "still open" mentions into a short list checked against GitHub, then files the rows he approves as GitHub issues on this fork.

## Locked decisions (Seth, 2026-12-08)

- Findings become GitHub issues on the fork, filed only after Seth approves the table. Seth turns Issues on in repo settings himself; Claude's account cannot change settings.
- The skill is an account skill, saved from a review card, like `dm-office-hours`. It needs project memory and the thread list, which only project sessions can read. The fork holds only this plan.
- Assumed until Seth's cards say otherwise: issues get one milestone and no labels; the Parked list moves into "Later" issues and retires.

## Chosen approach

A close copy of recovery-outreach's steps, with its phone-app parts (EAS builds, `app.json` versions, native-change gates, local session transcripts) replaced by this project's real sources: GitHub, project memory and threads. It stays read-only until Seth approves the table. The only writes are issues, issue comments and Parked-list edits he approves.

Rejected:

- Repo skill with a test: builder sessions can't see project memory or threads, so the best sources would be missing.
- Cards plus the Parked list, no issues: Seth chose issues so open work lives where PRs can link it.
- Automatic branch cleanup: deletes stay on Seth's approved list, one group at a time.

## Skill steps

1. **Start-up check.** Runs on Opus; on another model, say so in one line and stop.
2. **Gather.** Open PRs and their latest checks; PRs merged since the last sweep and their Follow-ups sections; all branches mapped to their PR; the Parked list and other project memory files; threads that are review-ready, blocked or done since the last sweep, read for unsorted hand-back items; existing issues, open and closed.
3. **Verify each item.** Fetch origin and judge by file content on `origin/main`, never local main or commit ids (squash merges hide landed work). For a PR, read state, draft, merge conflicts and the latest run of each check on its head (older pushes leave cancelled runs in the list). For main, note when its CI last finished green. A claim that can't be checked is marked "unverified, per the note".
4. **Drop what landed.** List it under "Already done".
5. **Dedupe.** Search issues by keywords and file paths; propose a comment on an existing issue instead of a new one.
6. **Propose the table.** Per row: title, evidence, priority (P0 breaks main, a rules answer or a hard line; P1 soon; P2 whenever), one milestone (the roadmap milestone it serves, "In-person co-pilot" or "Later"), the owning thread by title, and "needs Seth" in the title when a decision or protected action waits on him. Branches go in a separate list, grouped for a delete card. If nothing is new, say so and file nothing.
7. **Stop for approval.** A card with the table. File only approved rows, with Seth's edits, through `gh api` (REST): Problem with evidence, Done when, Verify by, Protected actions touched, Related. Branch deletes are their own card, one group at a time.
8. **Report.** Issues filed, comments added, items dropped as done, items left unverified, note-versus-repo mismatches. Then update the Parked list and stop.

## Start from

- recovery-outreach `.claude/skills/open-items/SKILL.md` and `scripts/open-items.test.mjs` (read-only source, never edited).
- This fork's open PRs, branches and PR Follow-ups sections; project memory `parked.md`; the project's thread list.
- The hand-run sweep of 2026-12-08: 7 open PRs, 54 branches, 41 PR hand-backs.

## Done when

- Seth saves `dm-open-items` from the review card.
- A sweep with the saved skill reproduces the 2026-12-08 hand-run findings (main red with fix PR 52, PR 41 conflicted, three decisions never carded, 45 merged branches) and shows no landed item as open.
- Once Issues are on, every approved row exists as an issue with one milestone and no labels, checked through the GitHub API.

## Wrong if

The table lists work that already landed; an issue is filed or a branch deleted without Seth's tap; book text appears in an issue on the public fork.

## Game system

None. The skill is project tooling and names no system.

## Steps that need a go

- Turning on Issues: Seth, in repo settings.
- Filing issues: each sweep's table card.
- Deleting branches: one card per group.
- No merge, label, paid run, deploy or secrets read is involved.

## Design map

No new link. The build touches no code area in `docs/design-map.md`; it adds this plan file and an account skill.

## Files

- `docs/plans/open-items-sweep.md`

## Assumptions and open questions

- Issue titles carry "needs Seth" because labels stay off (pending card).
- Moving the Parked list into issues changes the project rule "the rest go on the Parked list"; the coordinator would propose the new wording (pending card).
- Issue bodies on the public fork name files and section ids only, never book text, and nothing private from project memory beyond the work item.
- Milestones are created on GitHub when the first table is approved: M2, M3, M4, In-person co-pilot, Later.
- How far back a sweep looks (since the last sweep, 24 hours, 7 days) is open in the living doc.
