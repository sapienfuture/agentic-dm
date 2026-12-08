# Plan: strategy, close-out and skill guard

Date: 2026-12-08. Goal: port recovery-outreach's strategy, close-out and skill reminder to fit how this project works (cloud threads, a coordinator, a public repo), and add a guard that refuses other projects' skills inside the fork. Deeper prompt: ran. Planned in the thread "Add strategy, close-out and skill reminders"; doc: https://claude.ai/artifact/66kAvedc4bniKWhWKNrKeM

## Locked decisions (Seth, 2026-12-08)
1. Strategy runs on demand only: no morning thread, no daily log, no weekly scout (the scout is parked).
2. Close-out runs quietly on every coordinator wake, and posts a card only when a day's verdict changes. Seth can also ask for it any time.
3. The skill reminder is a short list on every message in repo sessions.
4. A three-layer guard against other projects' skills: a project-instructions rule (done); account-skill descriptions marked "agentic-dm only" or "recovery-outreach only"; and the hook below.
5. The guard blocks, and names the dm- skill to use instead. A warning would be read past.

Premises posted and not disputed: the strategy and close-out records live in project files and memory, never in git (public fork); the numbers come from a tested read-only script, never from the model; close-out never deletes branches or threads; the advisor messages the coordinator only after Seth OKs the exact text on a card.

## Chosen approach and why
Recovery-outreach's versions assume a Mac orchestrator that reads local session files and keeps its log on a git branch. Here the work runs in cloud threads, and the fork is public. So the repo gets the hooks and two small read-only scripts. The two skills the coordinator runs are account skills, proposed for Seth to save once the scripts are on main.

Repo, one PR:
- **Skill reminder** (`.claude/hooks/skill_reminder.py`, UserPromptSubmit). It adds about ten lines of context, never blocks, and exits 0 even on bad input. Each line names a skill by situation: start the reply with the skill in use; bigger than a one-line fix means dm-deeper-prompt then dm-office-hours; a bug or behavior change means test-driven-development; something broken means debugging-and-error-recovery; retrieval, rules or the DM agent means rules-eval-check; rules quoting, the DM agent, player visibility, access or protected actions means doubt-driven-development; before any PR, constraint-driven-development; issue to PR means work-issue; use only dm- skills and this repo's skills, never another project's, even when one shows in the list.
- **Skill guard** (`.claude/hooks/skill_guard.py`, PreToolUse, matcher `Skill`). It strips any plugin prefix (such as `anthropic-skills:`) from the skill name. If the name is on its recovery-outreach list and the fork has no `.claude/skills/<name>/` of its own, it exits 2 with a stderr message naming the fork's replacement, in the same style as `protected_actions.py`. The map: deeper-prompt to dm-deeper-prompt, office-hours to dm-office-hours, interview-me to dm-interview-me, strategy to dm-strategy, close-out to dm-close-out, orchestrate to dm-orchestrate, land to dm-land, design-review to dm-design-review. Recovery-outreach-only skills (device-check, migration, ota-release, preview-ota, testers-ota, version-bump, stripe-best-practices) get "no equivalent in this fork". Names the fork carries itself (test-driven-development and the rest) pass.
- **Strategy numbers** (`tools/workflow/strategy_numbers.py`). Read-only. It reads GitHub through `gh api` for a date range (7 days by default) and prints: merged PRs per roadmap area, taken from the `docs/plans/*.md` file the PR body links (otherwise "unlinked"); the share of merged PRs that touch only tooling (`.claude/`, `.github/`, `docs/`, `tools/`, AGENTS.md, CONSTRAINTS.md); ready PRs waiting on Seth with their age; and drafts idle more than a day. The logic is pure functions over the fetched JSON, so tests use fixtures and no network.
- **Close-out check** (`tools/workflow/close_out_check.py`). Read-only. It takes a JSON file of the day's threads that the coordinator writes from list_threads into `/mnt/project-files/agentic-dm-closeout/` (titles, states, PR numbers, open cards, anything running; no message text). It reads each PR's state from GitHub and prints four parts: clear; clear but only Seth can click; waiting, with what each waits on and its owner; and the day verdict, followed by a signature line. With `--last <signature>` and no change, it prints one "quiet:" line and exits 2. A thread is clear only when its PRs are merged or closed (or, for a plan-only thread, its plan is on main or in an open PR), nothing is running, and no card is unanswered.
- Wiring in `.claude/settings.json`, and one line per hook in `.claude/hooks/README.md`. AGENTS.md stays unchanged (it is at its word budget).

Account skills, proposed after merge: **dm-strategy** (on demand; runs strategy_numbers.py and quotes it without recounting; one recommendation across milestones 2 to 4 and the co-pilot; cards for decisions only; edits nothing), **dm-close-out** (every coordinator wake, quiet unless the verdict changes; one CLOSE OUT card with loose ends sorted by the follow-up rule; resolves only clear threads; never deletes), and the two owed description edits (dm-interview-me, dm-architecture-review).

Rejected: a morning Strategy thread and the weekly scout (Seth chose on demand); an evening-only close-out (Seth chose every wake); keyword-triggered reminders (they miss when skill use drifts); a warn-only guard (Seth chose block); a log on a git branch (it would make thread content public).

## Start from
- recovery-outreach, read-only: `.claude/skills/strategy/SKILL.md`, `.claude/skills/close-out/SKILL.md`, `.claude/hooks/skill-reminder.mjs`, `scripts/skill-reminder-hook.test.mjs`, `scripts/close-out.mjs`, `scripts/strategy-review.mjs`, `docs/plans/strategy-agent.md`.
- Fork: `.claude/hooks/protected_actions.py`, `tests/test_harness/test_hooks.py`, `tests/test_skills/test_skill_references.py`, `.claude/settings.json`, `docs/plans/roadmap.md`.
- The Claude Code hooks docs (UserPromptSubmit `additionalContext`; PreToolUse on the Skill tool): look them up at build time, never from memory.

## Done when
- New tests in `tests/test_harness/` fail before and pass after: the reminder prints valid UserPromptSubmit JSON under 10,000 characters, never blocks, and still exits 0 on empty or bad input; every skill it names is in `.claude/skills/` or on the hook's list of account dm- skills; settings.json wires both hooks; the guard refuses `deeper-prompt` and `anthropic-skills:office-hours` with the dm- name in its message; it allows `dm-office-hours`, `test-driven-development` and `pdf`; and it allows a listed name once the fork has its own `.claude/skills/<name>/`.
- Fixture tests in `tests/test_workflow/`: strategy numbers per area and the tooling share for a known PR set; close-out marks a thread with an open PR or an unanswered card as waiting, a merged idle thread as clear, and exits 2 on an unchanged signature.
- ruff is clean, `tests/test_skills` passes, and CI is green on the head. None of this needs Seth's books.

## Game system
None. This is harness and workflow work only.

## Time box
None (not an experiment).

## Wrong if
- The reminder ever blocks a prompt or errors on input.
- The guard refuses one of the fork's own skills, or lets `deeper-prompt` or `office-hours` through in the fork.
- Close-out resolves a thread whose PR is open or whose card waits on Seth.
- dm-strategy states a number the script didn't print.
- Any thread content, transcript or close-out file lands in git.

## Steps that need a go
None in the build. Merging needs Seth's merge word or tap at the PR's head with CI green. Saving the account skills is Seth's click on each card.

## Design map
No new link. These files sit outside `backend/`, and `docs/design-map.md` maps backend areas only, so no rows are touched.

## Files
- `.claude/hooks/skill_reminder.py`
- `.claude/hooks/skill_guard.py`
- `.claude/hooks/README.md`
- `.claude/settings.json`
- `tools/workflow/__init__.py`
- `tools/workflow/strategy_numbers.py`
- `tools/workflow/close_out_check.py`
- `tests/test_harness/test_skill_hooks.py`
- `tests/test_workflow/__init__.py`
- `tests/test_workflow/test_strategy_numbers.py`
- `tests/test_workflow/test_close_out_check.py`
- `docs/plans/strategy-closeout-skill-guard.md`

## Assumptions and open questions
- Whether the coordinator can resolve or archive other threads with its own tools. If not, those threads go in the "Seth clicks" part.
- The guard sees only a skill's name, so it can't tell a fork skill from another project's skill with the same name. The reminder covers that case. Don't clone another repo into a fork session's home folder unless you need it: a read-only clone on 2026-12-08 put recovery-outreach's skills in that thread's list.
- Whether CI collects the new `tests/test_workflow/` folder; the builder checks the pytest paths.
- Look back (2026-12-08, after the build): the outside proof held, and it caught two things that local runs missed. The floor guard flagged an empty `except` (local guards had run with `-m "not ci_only"`), and the PR scope check needs the template's `## Files deleted` section. The deeper prompt changed what was built: Python hooks and scripts that read threads and GitHub, in place of recovery-outreach's Mac transcript readers and a log kept on a git branch.
