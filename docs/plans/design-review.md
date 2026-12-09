# Plan: dm-design-review for the web screens

Date: 2026-12-08. Goal: every thread gets a design-review skill that scores a plan or the running web app against `web/DESIGN.md`, and the Solo screen gets its entry in that spec, in one PR. Deeper prompt: ran (automatic). Plan doc: https://claude.ai/artifact/E8VdbKYSCmAw1bq9QBwPs5

## Locked decisions (Seth, 2026-12-08)
- Real screens are checked by screenshots in the cloud: the skill starts the app on a seeded test campaign and screenshots each screen at desktop and phone width with the sandbox's Chromium. No phone and no Seth machine needed.
- The Solo screen's entry goes into `web/DESIGN.md` §8 in the same PR, so the first review has something exact to score against.
- A style guard test (fail on raw colors outside the tokens) is not in this build; it is on the Parked list.

## Chosen approach
A repo skill at `.claude/skills/dm-design-review/SKILL.md`, so builder subagents and every thread see it and it changes only through a PR. It keeps recovery-outreach's shape (two modes, areas scored 0 to 10, the one change that gets each area closest to 10, top three fixes) and its credit to garrytan/gstack `plan-design-review` (MIT), with every area rewritten for this app. Each finding names the DESIGN.md section behind it; DESIGN.md wins over general taste.

**Mode 1, a plan or a diff.** Read the plan, `web/DESIGN.md` and the screens' code. Free, any session.

**Mode 2, the running app.** Seed a throwaway campaign on the test Neo4j (port 7688) with one 13th Age 2e character and a short solo log, start the backend (`MODEL_AUTH=fake`) and `next dev`, and screenshot each screen in the change at 1440 and 390 px wide. No model calls, so no cost. Screenshots stay outside the repo and go to Seth with the scores.

**The nine areas, from DESIGN.md:**
1. Hierarchy: the screen's one primary action is chrome-filled and findable in one second (§3, §8).
2. The promise: book text, the DM's own words and model inventions are told apart by hue, glyph, word and serif at once (§6). This area matters most.
3. Tokens and color: only the §2 tokens; a source hue only where it marks a source.
4. Chrome ladder: selection and elevation by lightness, never shadow or a borrowed hue (§3).
5. Type: the §4 scale; Literata only for the book's voice; 16px floor and about 65 characters for book prose.
6. Space: the 4px grid, fixed row heights, and the panel or full-width layout §8 names for the screen (§5).
7. States: empty, loading and error each designed, including "the DM is thinking" and a failed roll.
8. Access: contrast numbers from DESIGN.md, keyboard reach, focus ring, readable at phone width.
9. Consistency: reuses `SourceMark`, the Shell and existing components rather than new ones.

**Shared screen harness (this plan owns it).** The "Add a solo play flow sweep" thread reuses it.
- `backend/scripts/seed_screens.py` seeds a 13th Age 2e campaign with one filled character and a short solo log on the test Neo4j, takes a campaign slug so each run can use a throwaway campaign, and refuses any port but 7688.
- `web/scripts/screens.mjs` starts the backend with `MODEL_AUTH=fake` and `next dev`, can stop and restart the backend on its own mid-run, and hands back a Playwright page.

**Rejected:** plan review only (misses what really renders); adding the style guard now (parked; no screen breaks it today).

## Start from
- recovery-outreach `.claude/skills/design-review/SKILL.md` (read only, never edited)
- `web/DESIGN.md` (§2 tokens, §3 chrome ladder, §4 type, §5 space, §6 provenance grammar, §8 per-screen list)
- The Solo screen from PR 42: `web/src/app/c/[campaign]/solo/page.tsx` and `web/src/components/solo/`
- `web/src/lib/palette.ts`, `web/src/components/product/SourceMark.tsx`, `web/src/lib/__tests__/hues.test.ts`
- `backend/scripts/create_campaign.py` for seeding

## Done when
- A test for `seed_screens.py` fails before the script exists and passes after, against the real test Neo4j; it also proves the script refuses port 7687. CI runs it.
- `web/DESIGN.md` §8 has a Solo entry covering chat, sheet panel, dice tray, escalation die and log drawer: layout, primary action, and which parts carry which source grammar.
- The skill runs once, end to end, in a cloud session on the Solo screen: screenshots at 1440 and 390 wide, nine scores, top three fixes. Scores and the screenshot list go in the PR body; the screenshots stay out of git.
- ruff, web tsc, eslint and vitest are clean locally; CI is green on the head.

## Wrong if
- A screenshot shows an empty or broken screen because the seed was incomplete, and the review scores it anyway.
- The skill scores against general taste instead of naming the DESIGN.md section behind each finding.
- Anything touches the development database (7687) or calls a paid model.
- The Solo entry describes something the Solo code does not do.

## Game system
13th Age 2e: the seed uses the `13th-age-2e` system and its sheet fields from the system module. The skill names no system; D&D 5e screens are reviewed the same way later.

## Time box
None: not an experiment.

## Steps that need a go
None in the build: no secrets, no paid runs, no deploys. Merging the plan PR and the build PR each needs Seth's merge card.

## Design map
No new link. Rows touched: N6 play screen (the Solo entry and the review), and through `scripts` N3 campaign memory and N8 game system for seeding. `scripts` is a composition root, so its imports are not counted. No two-way pair or loop is added.

## Files
- `.claude/skills/dm-design-review/SKILL.md`
- `web/DESIGN.md`
- `backend/scripts/seed_screens.py`
- `tests/test_scripts/test_seed_screens.py`
- `web/scripts/screens.mjs`
- `AGENTS.md` (one word-neutral mention under "How work flows": screens are reviewed with dm-design-review)

## Assumptions and open questions
- One PR, one Opus builder: the Solo spec entry and the scoring areas are design judgment.
- The build can start stacked on PR 42's branch (`claude/m3-solo-screen`) and merges main in once PR 42 merges; never rebase.
- The skill name is `dm-design-review`, matching the other ported skills.
- Open: whether builders must run this review on every PR that changes a screen (a `work-issue` step), or keep it optional.
