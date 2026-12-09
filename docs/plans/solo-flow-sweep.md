# Plan: solo play flow sweep (dm-flow-sweep)

Related: [Roadmap](roadmap.md), [Milestone 3](milestone-3-solo-screen.md), [Design map](../design-map.md)

2026-12-08. Goal: a dm-flow-sweep skill and a written solo-play bar let one Opus session walk 13th Age solo play end to end on Seth's computer and bring Seth one card of findings before players join.

Deeper prompt: ran (automatic). Approved by Seth 2026-12-08 23:14 (card: "Approve and build now"). Doc: https://claude.ai/artifact/AaC7cVGQd7h3AR67FFcD42

## Locked decisions (Seth, 2026-12-08)

- **Walk on Seth's computer, real setup** (card, 23:08). A Remote Control session runs his own backend and web app with his Claude sign-in. Not the cloud.
- **His dev database, with a new sweep campaign** (card, 23:08). Each sweep makes one campaign named `sweep-<date>` beside his, so the DM can look rules up in his books. It never edits or deletes anything else; Seth deletes sweep campaigns from a list he approves.
- **First run after PRs 42 and 50 merge** (card, 23:08), on main: the Solo screen and the reconcile check.
- **The skill lives in the fork's repo** (card, 22:47): `.claude/skills/dm-flow-sweep/` beside `docs/solo-bar.md`, in one PR.

## Chosen approach and why

Two files and one walk. `docs/solo-bar.md` is the bar: the numbered steps of the solo flow, what Pass looks like at each, three P-levels, and a numbered design-rules list that grows from Seth's card answers. `.claude/skills/dm-flow-sweep/SKILL.md` is the procedure: read, walk, findings table, one card, report. Like recovery-outreach's flow-sweep, a sweep writes no code, files nothing without Seth, and hands fixes to builders on his normal go.

The walk drives the browser app with Playwright from the Remote Control session. It reuses the shared page and backend-restart helper from the "Add design review for screens" thread (`web/scripts/screens.mjs`, draft PR 58), but not its seed, which writes only to the test database. The walk ends by running the reconcile check on the session it just played.

Kept from the source: Opus only, one flow per session, Pass or Fail per step, P-levels, a findings table, one design card per flow, each answer becoming a numbered bar rule. Dropped as phone-only: rings, reboots, permission prompts, crisis lines, payments, test-phone IDs.

Rejected: a cloud walk on the fake DM (misses the real setup); a code read only (misses broken screens); a permanent browser test in CI (parked).

## The solo bar (first draft of docs/solo-bar.md)

Each step gets Pass or Fail plus a screenshot kept outside git. P0: game state lost or wrong, or a wrong rules quote. P1: a step can't be finished. P2: confusing but finishable.

1. Create a campaign named `sweep-<date>` with system 13th Age 2e. Its settings show 13th Age.
2. Add a hero and fill the sheet: abilities, HP, AC/PD/MD, recoveries, backgrounds, icon relationships, one power with a per-battle box. Save, reload, the values stay.
3. Open the Solo tab. Chat, sheet, dice tray, escalation die and log drawer all show.
4. Start a session and play a turn. The DM on Claude replies in 13th Age terms.
5. Ask a rules question. The DM quotes the 13th Age book word for word and names the section.
6. Roll from the tray. The dice and total shown match the log's roll entry.
7. Start a battle and play rounds. The escalation die rises by one each round and stops at 6.
8. Take a GM sheet change (damage, a recovery spent, a condition gained). It applies right away, shows on the sheet and is in the log.
9. Steer the story to a hit that would drop HP to 0. It arrives as a proposal and the sheet waits. Accept applies it. A second such proposal gets Reject, and nothing changes.
10. Undo the last applied change. The sheet goes back and the log shows the undo.
11. Edit the sheet by hand from the Solo screen. The change is logged as manual.
12. Stop and start the backend, then reload. Session, log, sheet, escalation die and any waiting proposal all come back as they were.
13. Run the reconcile check on the session. It exits clean, or each mismatch becomes a finding.

## Start from

- recovery-outreach `.claude/skills/flow-sweep/SKILL.md`: the source, read only, never edited.
- `backend/api/routes/solo.py`, `backend/campaign/solo_log.py`, `backend/campaign/solo_changes.py`: session, turn, roll, accept, reject, undo, and the saved log.
- `backend/api/routes/table.py`: campaign create with its system, the sheet, the sheet log.
- `backend/system/thirteenth_age.py`: the escalation die, the 0 HP rule (`needs_ok`), the sheet fields.
- PR 42 (Solo screen) and PR 50 (`reconcile_solo`, `evals/solo-13th-age.yaml`).
- PR 58 `web/scripts/screens.mjs`: the shared page and backend-restart helper.

## Done when

- The skill and bar merge in one PR with CI green.
- The first sweep, after PRs 42 and 50 merge, writes Pass or Fail on all 13 steps, each with a screenshot.
- The reconcile check runs on the swept session and its result is in the report.
- Seth gets one findings card, and the look-back line says whether the sweep found anything the unit tests missed.

## Game system

13th Age 2e. Its specifics stay in `backend/system/thirteenth_age.py`. The bar names sheet fields by the labels the system declares, so a D&D 5e bar later is a second bar file, not a change to the skill.

## Wrong if

A step passes only by reading code; the restart step passes on a page reload while the backend never stopped; or anything other than the sweep campaign changes in the dev database.

## Steps that need a go

Hard rules in the skill:

- **One campaign only.** Before any write, the sweep confirms the target is that day's `sweep-<date>` campaign. It never edits, resets or deletes another campaign or any canon data.
- **No secrets.** It never reads `.env`. If a key shows up anywhere, it stops and tells Seth.
- **Nothing from the walk goes in git.** Screenshots, the play log and DM replies can hold book quotes, so they stay outside the repo. Findings in GitHub name steps and log entry numbers, never book text.
- **Procedure only.** No code, no build, no merges.

Each on its own card:

- The live DM turns in each sweep: about 15 to 20 turns on Seth's Claude sign-in. PR 50's estimate for a 15-turn scene is about 51k tokens in and 4.5k out: no per-token charge on his subscription, about $0.15 on an API key. "Not yet" first.
- Starting the Remote Control session, through its usual prompt.
- Filing issues from the findings, through `/dm-open-items`: only what Seth approves.
- Deleting old sweep campaigns, only from a list Seth approves.

## Design map

No new link. The build adds two docs and touches no backend area. The bar exercises N2 solo DM, N3 campaign memory, N6 play screen and N8 game system.

## Files

- `.claude/skills/dm-flow-sweep/SKILL.md`
- `docs/solo-bar.md`
- `docs/plans/solo-flow-sweep.md`

## Assumptions and open questions

- Seth's computer has Playwright's Chromium, or the session installs it outside the repo on first run (no package change in the fork).
- PR 58's helper can open pages and restart a backend without seeding the test database. If not, the sweep drives Playwright directly and the restart is a plain stop and start.
- AGENTS.md is at its word budget, so the skill is not named there; the work-flow skills list in AGENTS.md can pick it up in a later word-neutral edit.
