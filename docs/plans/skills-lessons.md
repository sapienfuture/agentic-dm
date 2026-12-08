# Plan: fold the last two days' lessons into the fork's skills and agents

Date: 2026-12-08. Goal: the repo's skills, agents and AGENTS.md stop contradicting Seth's current rules, and builders (who never see the project instructions) get the few rules they need. Deeper prompt: ran (automatic).

## Why these files
Builder, skeptic and locator subagents read only AGENTS.md, their agent file and their brief. Project instructions don't reach them, so a lesson that changes how a builder works must live in the repo. Coordinator-only lessons (offer parallel work, progress pulse, announcing a new repo) stay in the project instructions and are not copied.

## Edits (each one or two lines)
1. AGENTS.md, Game systems: "Only D&D 5e exists today" becomes "13th Age 2e comes first and D&D 5e second; add no others." (stale since Seth's 19:29 pick). How work flows: "Opus plans; Sonnet builds" becomes "Opus plans and takes judgment-heavy builds; Sonnet builds the rest." Word-neutral: AGENTS.md is 684 of its 685-word budget, so cut the same number of words elsewhere; never raise the limit.
2. docs/plans/roadmap.md line 30: same 5e line as item 1.
3. .claude/agents/builder.md:
   - CI setup failure: replace "re-run it once" with the project rule: don't re-run or push; check main, and if main failed the same way tell the coordinator once and stop. (Today it contradicts the project instructions.)
   - Stacked builds: when the brief names a green, unmerged parent PR, branch from the parent; when the parent merges, merge main in. Never rebase or force-push a pushed branch.
   - Time box: when tuning or an experiment stalls short of its target, stop and hand back the honest score with options.
   - Default to one PR for the piece, not one per area.
4. .claude/skills/work-issue/SKILL.md, step 3: the same stacking line (branch from a green unmerged parent named in the issue or brief).
5. .claude/skills/rules-eval-check/SKILL.md:
   - Speed beside accuracy: report lookup time before and after (median and slowest; CI budget 0.3 s and 1 s once the rules-reader plan lands; until then, CI log timing). A slowdown blocks ready like a score drop.
   - Where it runs: evals that need Seth's books (13th Age, his 5e books) run locally or in builder sessions on his machine, never in CI. A cloud session can't run the SRD eval (no PDF, embedding model or tiktoken file): it cites the CI run's numbers instead.
6. .claude/agents/skeptic.md: "5e specifics outside the single system module" becomes "game-system specifics outside their system's module"; add "a rules-lookup change with no speed numbers, or one that slows lookup".
7. .claude/agents/locator.md: for "is X still used?" questions, check the import graph (grimp or ast), not a one-line grep (a multi-line import fooled grep in D2).
8. .claude/skills/test-driven-development/SKILL.md: never run two suites against one test Neo4j at once (fixtures clash); in a cloud session, pull the Neo4j image from mirror.gcr.io and use the offline tiktoken file (two lines).

## Done when
- `uv run pytest -q tests/test_guards -m "not ci_only"` and tests/test_design pass (AGENTS.md word budget, design-map links), and CI is green on the PR head.
- `grep -rn "Only D&D 5e" AGENTS.md docs/plans/roadmap.md .claude` finds nothing.
- builder.md no longer says "re-run it once".

## Wrong if
- AGENTS.md's word limit is raised, or a rule is dropped to make room.
- Any project-instruction text is copied wholesale into a skill a builder doesn't need.

## Design map
No new link. Docs and agent files only.

## Files
- `AGENTS.md`
- `docs/plans/roadmap.md`
- `.claude/agents/builder.md`
- `.claude/agents/skeptic.md`
- `.claude/agents/locator.md`
- `.claude/skills/work-issue/SKILL.md`
- `.claude/skills/rules-eval-check/SKILL.md`
- `.claude/skills/test-driven-development/SKILL.md`

## Steps that need a go
Merge only. One draft PR, built on Sonnet.

## Not changed
- dm-architecture-review: already uses an import graph and plans for a second system; nothing stale.
- constraint-driven-development, debugging-and-error-recovery, doubt-driven-development, handback-checker: nothing from these lessons applies.
