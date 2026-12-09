---
name: dm-flow-sweep
description: Walk 13th Age solo play end to end against docs/solo-bar.md on Seth's computer. Runs only when Seth says "flow sweep" or "sweep solo play". One Opus session, one flow. Writes no code; files issues only after Seth approves; brings one design card.
disable-model-invocation: true
---

# /dm-flow-sweep

Plan: `docs/plans/solo-flow-sweep.md` (Seth approved it 2026-12-08). The bar, the P-levels and the design rules live in `docs/solo-bar.md`. A sweep checks the whole solo flow against that bar instead of chasing bugs one at a time. Seth starts it.

The first sweep runs after PRs 42 (Solo screen) and 50 (`reconcile_solo`) are merged, on main.

## Rules

- **Procedure only.** A sweep writes no code, runs no build, merges nothing, adds no labels, and takes no protected action (AGENTS.md › Protected actions). Fixes go to builders as ordinary pieces.
- **Opus, one flow per session.** Confirm you run on Opus; if not, tell Seth in one line to switch the model and stop.
- **Where it runs.** On Seth's own computer, through a Remote Control session started with its usual approval prompt: his backend, his web app, his Claude sign-in. Not the cloud.
- **One campaign only.** Each sweep makes one campaign named `sweep-<date>` in the development database, with system 13th Age 2e, so the DM can look rules up in his books. Before any write, confirm the target is that day's `sweep-<date>` campaign. Never edit, reset or delete any other campaign or any canon data. Seth deletes old sweep campaigns from a list he approves.
- **No secrets.** Never read `.env`. If a key shows up anywhere, stop and tell Seth.
- **Nothing from the walk goes in git.** Screenshots, logs and DM replies can hold book quotes, so keep them outside the repo (in a sweeps folder beside the repo on Seth's computer, one subfolder per date, never in the working tree). Findings on GitHub name steps and log entry numbers, never book text.
- **Cost card first.** The walk needs about 15 to 20 live DM turns. PR 50's estimate for a 15-turn scene is about 51k tokens in and 4.5k out: no per-token charge on Seth's subscription, about $0.15 on an API key. Show a plain-English decision card with "Not yet" first, and play no live turn until Seth taps go.
- **Nothing is filed without Seth.** Issues go through `/dm-open-items`, only what he approves.
- Talk to Seth in plain English, no code; every question is a decision card with your pick (AGENTS.md › Talking to Seth).

## Steps

1. **Read.** `docs/solo-bar.md`; the code behind the flow: `backend/api/routes/solo.py` (session, turn, roll, accept, reject, undo), `backend/campaign/solo_log.py` and `backend/campaign/solo_changes.py` (the saved log and sheet changes), `backend/api/routes/table.py` (campaign create with its system, the sheet, the sheet log), `backend/system/thirteenth_age.py` (escalation die, the 0 HP rule `needs_ok`, sheet fields); and the open issues that touch solo play.
2. **Walk the flow** in order, writing Pass or Fail next to each of the 13 steps, with a screenshot kept outside git. Drive Seth's web app with Playwright. Reuse `web/scripts/screens.mjs` (the shared page and backend-restart helper) for pages and restarts if it can run without the test-database seed; if not, use plain Playwright and a plain stop and start. Step 12 must really stop the backend process (check it is gone), not just reload the page. Step 13 runs `uv run python -m backend.scripts.reconcile_solo` on the swept session. Name sheet fields by the labels from `GET /api/table/system`.
3. **Write the findings table.** One row per finding: what you saw, the step, a P-level from `docs/solo-bar.md`, and whether a design rule covers it (the rule number, or "no rule").
4. **Start P0s right away.** A P0 does not wait for the card: propose it to the coordinator as a piece the same turn.
5. **File issues** through `/dm-open-items`: show the table, wait for Seth, file only what he approves. Put the P-level line in the body.
6. **Send rule-covered findings to builders** as ordinary pieces, on Seth's go. The sweep never builds them itself.
7. **Bring Seth one design card for the flow**, with only the findings that need a design choice: a recommendation and two or three options each, at most 4 questions (split a second card if more). Each answer becomes a numbered rule in `docs/solo-bar.md`, added through a docs PR.
8. **Report.** Steps passed and failed, findings by P-level, issues filed, pieces handed to builders, the card, what you skipped, and one look-back line: did the sweep find anything the unit tests missed. Then stop.
