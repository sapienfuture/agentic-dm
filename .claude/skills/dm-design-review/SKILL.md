---
name: dm-design-review
description: Scores a plan, a diff or the running web app against web/DESIGN.md on nine areas, 0 to 10, with the one change that lifts each area under 8 and the top three fixes. Use before a PR that changes a screen is marked ready, or when Seth asks how a screen looks.
---

# Design review

`web/DESIGN.md` is the spec. Every score names the DESIGN.md section behind it; where the spec and general taste differ, the spec wins. If the spec says nothing about what you see, say so and score only what it covers. Be direct: a 4 is a 4.

Adapted from garrytan/gstack `plan-design-review` at commit e5107cc (MIT, © Garry Tan).

## Pick the mode

- **Mode 1, a plan or a diff.** Read the plan or the diff, `web/DESIGN.md` (§2 tokens, §3 chrome ladder, §4 type, §5 space, §6 provenance grammar, §8 the screen's entry) and the screen's code. Free, any session.
- **Mode 2, the running app.** Use it whenever the change renders: it catches what code reading misses. No model calls, no cost.

## Mode 2 steps

1. Test Neo4j up: `docker compose up -d neo4j-test`, then `uv run python -m backend.scripts.apply_schema` with `NEO4J_URI=bolt://localhost:7688`. Never 7687.
2. Screenshot each screen in the change at 1440 and 390 wide, from `web/`:
   `node scripts/screens.mjs --slug pytest-screens --out /tmp/design-review --path '/c/{slug}/solo'`
   `web/scripts/screens.mjs` seeds the table with `python -m backend.scripts.seed_screens` (a filled 13th Age 2e character, a short solo log, a battle on), starts the backend with `MODEL_AUTH=fake` and `next dev`, and prints the files. For loading, error and empty states, import `openScreens` from it and drive the page (stop the backend for the error state).
3. Open every screenshot before scoring. If one is blank, broken or missing what the seed put there (sheet, log, escalation die), stop: fix the seed or the harness, don't score it.
4. Keep screenshots outside the repo. Show them to Seth with the scores.

## The nine areas

1. **Hierarchy** (§3, §8): the screen's one primary action is gold-filled with a ground-colored label, once, and found in one second; game moments stand out by size and weight, in ink.
2. **The promise** (§6): book text, the DM's own words and model inventions are told apart by hue, glyph, word and face at once. The DM's voice: story plain, a quoted rule as a book block with its citation, a ruling with nothing behind it as an invented block. This area matters most.
3. **Tokens and color** (§2): only the tokens; a source hue only where it marks a source; gold only as chrome, never on a source or a game moment.
4. **Chrome ladder** (§3): hover and selection by lightness, the selected tab's gold underline, the gold focus ring; never a shadow or a source hue.
5. **Type** (§4): the scale; Cinzel only for screen titles and the campaign name; Literata only for the book's voice; 16px floor and about 65 characters for book prose; numbers in Geist Mono.
6. **Space** (§5, §8): the 4px grid, fixed row heights, and the panel or full-width layout the screen's entry names.
7. **States**: empty, loading and error each designed, including "the GM is thinking" and a failed roll.
8. **Access** (§2 contrast, §3 focus): the contrast numbers, keyboard reach, a visible focus ring, 44px targets and readable text at 390 wide.
9. **Consistency**: reuses `web/src/components/product/SourceMark.tsx`, the Shell, `CHROME` from `web/src/lib/palette.ts` and existing components rather than one-off classes.

## Scoring

For each area: a score from 0 to 10, the section, and in Mode 2 the screen, width and what was seen. Where the screen's §8 entry has a Today and a Target, score against the Target. For anything under 8, say what a 10 looks like and the one change that gets closest. End with the three fixes that matter most, in order.

## Reporting

To Seth: plain English, no code, lead with the scores. In a PR body: the nine scores, the top three fixes and the screenshot file list, never the images.
