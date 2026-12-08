# Milestone 3 plan: solo play screen (13th Age first)

Date: 2026-12-08. Living version: https://claude.ai/artifact/UexAUHrnJEFXRBTWFmyuBR

Goal: a Solo tab where Seth plays a 13th Age 2e character with Claude as the GM. Chat, sheet, dice tray and escalation die sit on one screen, and every roll and sheet change in chat is in a saved play log.

Deeper prompt: ran. A game-UX designer and a referee would insist the sheet is the only place HP changes. Today it isn't: the GM agent's in-memory HP tracker is separate from the stored sheet, and the chat itself isn't saved.

## Locked decisions (Seth, 2026-12-08)

- System: 13th Age 2e first for solo play. D&D 5e second, through the same system module.
- Sheet: play-ready core. That means abilities, HP, AC, PD and MD, recoveries, One Unique Thing, backgrounds, icon relationships, and powers Seth types in, with per-battle, per-arc and daily boxes to tick.
- Screen: a new Solo tab per campaign. Play (in-person running order) and Lab stay as they are.
- Streaming replies: not yet. Each reply shows whole once its checks pass.
- Standing rules: game-system specifics live in the system module, and a campaign names its system. Quotes are verbatim slices. Book text, including the 13th Age PDFs, is never committed.

## Chosen approach and why

The sheet becomes the only record of a character's state, and a play log records every change to it. Each system module declares its sheet: which fields exist, their types, which ones the GM may change in play, and its conditions. The screen draws the sheet from that declaration, so 5e later is a new declaration, not a new screen.

- **Sheet store.** Today's `:Vitals` node (HP, temp, death saves, conditions, notes) grows into a sheet whose fields come from the campaign's system. Writes still go through one function in `backend/campaign/characters.py`, which checks each field against the system's declaration. Every write also appends a log entry: who, when, which field, from and to, and why (a roll id or a turn id).
- **Play log.** A solo session stores each turn (Seth's words and the GM's reply), each roll (from the one roller in `backend/system/dice.py`, which milestone 2 builds) and each sheet change, in order. A server restart loses nothing.
- **GM tools.** One tool, `change_sheet`, changes HP, recoveries, conditions and power uses, only through the sheet write. A second, `escalation`, starts a battle, advances the die each round and ends the battle. The die is battle state in the log, never sheet state. The unused HP tracker in `backend/agents/tools.py` (CombatState, apply_damage and friends) is deleted.
- **Dice tray.** Buttons for d20 attacks, recoveries and icon rolls, plus free notation. It calls the server, which rolls with the same roller the GM uses and logs the roll. The browser never makes random numbers.
- **Reconcile check.** A script reads a session's log and its chat. Every roll result and every HP or recovery number the GM wrote must match a log entry. CI runs it on a scripted 13th Age scene with the fake model, and Seth runs it after his live session.

Rejected:

- Chat inside the Play page, or bolted onto the Lab: Seth chose a separate Solo tab.
- Keeping the in-memory tracker and syncing it to the sheet: two records of HP that can disagree.
- Rolling in the browser: the GM couldn't trust the result, and the log couldn't prove it.
- A 13th Age-only sheet built into the screen: it breaks the design guard and blocks 5e.

## Start from

- `backend/campaign/characters.py`: the `:Vitals` node, `WRITABLE`, `_clean` and `write_state`. Write authority is the character's own player or the DM, in `backend/api/routes/table.py` (`_may_write_vitals`). It keeps only the last writer, with no history.
- `backend/agents/tools.py`: `CombatState`, `apply_damage`, `add_condition`, `apply_healing`. The model never calls these, so the GM can't change HP today.
- `backend/api/routes/lab.py`: `chat` and `_agent_for`. Agents live in process memory, and only the subgraph is saved (`_save_memory`), not the transcript.
- `web/src/app/c/[campaign]/character/page.tsx` and `party/page.tsx`: today's vitals editing. `web/src/components/ChatPane.tsx`: the Lab chat. `web/src/lib/api.ts`: 1,162 lines, so new calls go in their own file.
- Milestone 2's interface (draft, agreed with that thread): `backend/system/__init__.py` (`GameSystem`, `get_system`), `campaign.system`, `backend/system/thirteenth_age.py`, and `backend/system/dice.py` (`roll(expression, rng=None)`, which returns each die, the modifier and the total).
- Seth's 13th Age 2e drafts in project files (Heroes' Handbook ch. 2 "Creating Characters", the combat chapter, the escalation die). They are read for field names only, and never committed.

## Pieces and order

Four PRs, each test-first with the red run in the PR. None starts before milestone 2's system module and roller are merged, because they share `backend/system/`.

1. **Sheet and its log** (Opus builder; it's a data-model call). Add `SHEET_FIELDS` and `CONDITIONS` to the `GameSystem` protocol. Declare them in `thirteenth_age.py` and `dnd5e.py` (5e keeps today's vitals fields, so nothing changes for 5e). Turn `:Vitals` into a sheet validated against the campaign's system, and add an append-only `:SheetChange` log. Existing vitals routes and pages keep working.
2. **Play log and GM tools** (Opus builder, skeptic review; it touches the GM agent). Add the solo session store (turns, rolls, sheet changes, battle start, rounds and end). Add a `/api/solo` route for a turn, a tray roll and the log. Add the `change_sheet` and `escalation` tools to milestone 2's tool loop, and delete the in-memory tracker. Waits for milestone 2 PR 2.
3. **Solo screen** (Sonnet builder). A new `c/[campaign]/solo` page with chat, a sheet drawn from the system's declaration, the dice tray, the escalation die and a log drawer. Calls live in a new `web/src/lib/solo.ts`. It can start once piece 1 merges, against piece 2's agreed request shapes.
4. **Reconcile check and scripted scene** (Sonnet builder). `backend/scripts/reconcile_solo.py`, plus `evals/solo-13th-age.yaml`: about 15 turns with a battle of 3 rounds, damage, a recovery, a condition and an icon roll. CI runs it on the fake model. The live run needs Seth's go, with `--estimate` first.

## Done when

- A sheet test fails before piece 1 and passes after. A 13th Age campaign refuses a 5e-only field and accepts `recoveries`. A 5e campaign's existing vitals tests pass unchanged. Every write leaves exactly one log entry with from, to and why.
- An import test shows that nothing outside `backend/system/` names a 13th Age or 5e field, condition or die. It starts red if any screen or agent file hard-codes one.
- After piece 2, `CombatState` and its HP functions are gone. A test proves the GM's `change_sheet` call moves the stored sheet, and that a refused change (e.g. a field the system doesn't have) leaves the sheet and log untouched.
- A restart test: stop the app mid-session, start it again, and the solo log returns every turn, roll and sheet change in order.
- `reconcile_solo.py` passes in CI on the scripted 13th Age scene with the fake model. It is shown failing on a planted bad reply (a roll with no log entry, and an HP number the sheet never held).
- Vitest covers the sheet drawn from both systems' declarations and a tray roll that shows the server's dice, not the browser's.
- Seth's live 30-minute solo session ends with the reconcile check reporting zero mismatches (the roadmap's milestone 3 bar).

## Wrong if

- Chat shows a roll, HP, recovery count or condition that the log and sheet don't have.
- The browser makes a random number, or the GM states a roll it never made.
- A field name like `recoveries` or `escalation` appears in a screen or agent file instead of the system module.
- A restart loses any part of a session.
- A 5e page or test changes behaviour.

## Steps that need Seth's go

- The live solo session: a card first with `--estimate` output (free on his Claude plan; the API-key cost shown too). "Not yet" comes first.
- Each merge, on his word for that PR at its head with CI green.
- No change to who may write a sheet: the own-player-or-DM rule stays as it is. If a piece needs to change it, that's a separate card.
- Nothing from the 13th Age PDFs goes in git. Field names and condition names are game terms, not book text.

## Design map

- N6 play screen: its owner gains `web/src/app/c/[campaign]/solo/` and `web/src/lib/solo.ts`. The web rule (screens use components and lib, lib uses neither) holds, so no new web link.
- N8 game system: the row's "D&D 5e only for now" becomes "13th Age 2e and D&D 5e", and `system` gains sheet fields and conditions. Milestone 2 adds `thirteenth_age.py` and `dice.py`.
- N3 campaign memory: gains the sheet log and the solo session log.
- New one-way link `campaign -> system`, so the sheet write can check fields against the campaign's system. `system` imports nothing from `campaign`, so no two-way link. Milestone 2 adds `agents -> system`.
- Coupling removed: the GM's second HP record (`CombatState` in `agents/tools.py`) goes. It is guarded by the `change_sheet` test and the import test that keeps system field names inside `backend/system/`.

## Files

- `backend/system/__init__.py`
- `backend/system/thirteenth_age.py`
- `backend/system/dnd5e.py`
- `backend/campaign/characters.py`
- `backend/campaign/solo_log.py`
- `backend/agents/tools.py`
- `backend/agents/sheet_tool.py`
- `backend/agents/dm_agent.py`
- `backend/api/routes/solo.py`
- `backend/api/routes/table.py`
- `backend/api/main.py`
- `backend/scripts/apply_schema.py`
- `backend/scripts/reconcile_solo.py`
- `evals/solo-13th-age.yaml`
- `tests/test_campaign/test_sheet.py`
- `tests/test_campaign/test_solo_log.py`
- `tests/test_agents/test_sheet_tool.py`
- `tests/test_api/test_solo_routes.py`
- `tests/test_design/test_system_terms.py`
- `tests/test_scripts/test_reconcile_solo.py`
- `web/src/app/c/[campaign]/solo/page.tsx`
- `web/src/components/solo/`
- `web/src/components/product/Shell.tsx`
- `web/src/lib/solo.ts`
- `docs/design-map.md`

## Assumptions and open questions

- Milestone 2's system interface is a draft until Seth approves its revised plan. If the names change, piece 1 follows them.
- 13th Age rules lookup (citations from Seth's drafts) belongs to milestone 2's re-plan. Milestone 3's scripted scene checks rolls and sheet changes, not citations.
- The sheet fields come from the Heroes' Handbook ch. 2 character creation section. The builder reads the PDF locally for names, and the drafts may change before print.
- Powers are typed in by Seth, never filled from the book. Auto-building a sheet from a class is parked.
- One player, one active character per solo campaign. Seth is both its player and its DM, so the existing write rule already lets the GM's tool change his sheet.
- Decided (Seth, 2026-12-08, "Right away, except death"): the GM's sheet changes apply straight away, except a change that would drop a character to 0 HP or below or kill it. That one waits as a proposal for Seth's accept, and a reject drops it. Each system module declares which changes need the OK (`needs_ok`). Every change is logged and can be undone once from the log.
- The live session counts against Seth's Claude plan limits.
