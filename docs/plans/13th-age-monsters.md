# Plan: 13th Age monsters fight with their real powers

Related: [Roadmap](roadmap.md), [Milestone 3](milestone-3-solo-screen.md), [Milestone 4](milestone-4-maps.md), [Design map](../design-map.md)

2026-12-08. Goal: in solo play, 13th Age 2e foes attack with their own stat blocks, and the dice, not the GM, decide which triggered powers fire.

Deeper prompt: ran (automatic). Approved by Seth 2026-12-08 20:22 (card): build after M3 pieces 1-2 and M4 piece 1, on Build now. Doc: https://claude.ai/artifact/Ph89U2Fz28MMif2d9crzBQ

## Locked decisions (Seth, 2026-12-08)

- 13th Age 2e first; 5e monsters are parked.
- Source (card, 20:21): a free local reader pulls the stat blocks from the GM's Guide chapter 10, with no AI cost, and lists any monster it can't read so it can be typed in by hand.
- Monster data from the books lives only in a local, uncommitted cache under `data/` (gitignored), like rules passages. Git holds code, a schema, and invented test monsters.

## Chosen approach and why

- **Code resolves every foe attack.** A GM tool `foe_attack(foe, attack, target)` rolls the d20 through the one roller (`backend/system/dice.py`), adds the attack bonus, compares to the hero's AC, PD or MD from the sheet, picks hit or miss damage, and fires every trigger the natural roll earns (natural 16+, even or odd hit, even miss, a range such as 16 to 18, natural 1 or 20 crits). Damage, ongoing damage and conditions with their save (easy 6+, normal 11+, hard 16+) go through M3's `change_sheet` write. Riders the code can't apply are handed to the GM as the stat block's own words, to narrate. The GM chooses which foe acts, which attack, and the target; it never chooses the roll or the trigger.
- **Every foe attack is logged** in the M3 solo log: foe, attack, natural roll, total, defense, hit or miss, triggers fired, sheet changes. M3's `reconcile_solo.py` grows a check that each logged trigger matches its natural roll.
- **Foes are battle state.** Adding a foe to a battle copies its stat block from the cache into the battle with an id and current HP. Mooks share one HP pool per mob, and damage spills from one mook to the next, as the GM's Guide says. Limited-use powers are marked used. Nastier specials are off unless the GM turns them on when the foe is added.
- **The stat-block reader** (per the source decision) fills the cache from the GM's Guide chapter 10 and prints a coverage report: monsters read, monsters whose defenses, HP and attack bonus sit within the book's baseline table for their level and strength, and a list of misses to type in by hand.
- **Monster rules live in the system module.** The stat-block shape, trigger kinds and save targets live in `backend/system/thirteenth_age_monsters.py`, behind the `GameSystem` protocol, so nothing in agents or screens names a 13th Age term.

Rejected: paid AI extraction of the chapter (costs money, and the layout is regular enough for code). Typing in monsters only as needed (slow to grow). The GM reading the stat block and rolling for itself (it can invent triggers, and nothing can check it).

## Start from

- GM's Guide 05-22 draft, chapter 10 "Monsters": rules for monsters, the monster list by level and role, about 130 alphabetical stat blocks, and the Baseline Stats tables (standard, mook, weakling, elite, double- and triple-strength). Two-column layout.
- GM's Guide chapter 9, Building Battles and Monster Roles (M4 piece 1 uses the roles).
- PR 32: `backend/system/__init__.py` (`GameSystem`, `get_system`), `backend/system/thirteenth_age.py`, `backend/system/dice.py` (`roll`, `Roll`, `Die`).
- M3 plan: the sheet write in `backend/campaign/characters.py`, `backend/campaign/solo_log.py`, `change_sheet`, the escalation die, `reconcile_solo.py`, `evals/solo-13th-age.yaml`.
- M4 plan piece 1: combatants, positions (engaged, nearby, far away), roles, logged foe intents.

## Pieces and order

Each PR test-first with the red run in its body. None starts before M3 pieces 1 and 2 and M4 piece 1 merge, since they share the solo log and battle state.

1. **Stat blocks and triggers** (Sonnet builder). The stat-block shape, trigger kinds, and a pure `resolve_attack` with a seeded roller. Tests use invented monsters typed into the test files, never book monsters.
2. **Bestiary reader** (Sonnet builder). `backend/scripts/read_bestiary.py` reads chapter 10 into `data/13th-age-2e/monsters.json` and prints the coverage report. Its tests on real pages are `corpus` tests (skip in CI); CI tests a small invented stat block laid out like the book.
3. **Foes in battle** (Opus builder, skeptic review: it touches the DM agent). Add-foe, `foe_attack`, foe HP and mook pools, limited uses, nastier-specials switch, logging, and the reconcile check for triggers.
4. **Scripted battle** (Sonnet builder). Extend `evals/solo-13th-age.yaml` with a battle against invented foes that covers 16+, even hit, odd hit, even miss, a mook mob, a limited use and an immediate save. CI runs it on the fake model.

## Done when

- Seeded tests fail before piece 1 and pass after: the right triggers fire on natural 16, 15, an even hit, an odd hit, an even miss, 1 and 20, and none fire otherwise.
- The reader's coverage report on Seth's machine: at least 90% of chapter 10's stat blocks read, and each read block's AC, PD, MD, HP and attack bonus within the baseline table for its level and strength (or listed as a miss). The list of misses is in the PR.
- `reconcile_solo.py` passes on the scripted battle in CI and fails on planted bad replies: a trigger the roll didn't earn, a foe attack with no log entry, and mook damage that didn't spill.
- A git check: no file under `data/` and no stat-block text from the books is in the diff of any piece (the public-repo hook and a test that the cache path is gitignored).
- Seth's live solo battle against a book monster ends with zero reconcile mismatches.

## Wrong if

- The GM states a trigger, damage or condition that the log doesn't hold.
- A trigger fires on a roll that doesn't earn it, or a foe uses a limited power twice.
- Mooks lose HP one by one instead of as a mob.
- Any monster text from the books shows up in git, a PR body, or an eval file.
- A 13th Age term appears in agents or screens instead of the system module.

## Steps that need Seth's go

- None paid: the reader runs locally with no AI. Any later AI pass over the misses would need its own estimate and card.
- The live solo battle: a card first with `--estimate` output, "Not yet" first.
- Each merge, on his word for that PR at its head with CI green.
- Nothing from the 13th Age PDFs goes in git; test monsters are invented.

## Design map

- N8 game system: `system` gains the stat-block shape, trigger kinds and `resolve_attack` (`thirteenth_age_monsters.py`). It imports only `dice` within `system`.
- N2 solo DM: agents gain the `foe_attack` and add-foe tools through the existing `agents -> system` and `agents -> campaign` links (added by M2 and M3).
- N3 campaign memory: the solo log gains foe attacks and foe battle state.
- No new link. `system` still imports nothing from `campaign` or `agents`.

## Files

- `backend/system/__init__.py`
- `backend/system/thirteenth_age.py`
- `backend/system/thirteenth_age_monsters.py`
- `backend/campaign/solo_log.py`
- `backend/campaign/battle.py`
- `backend/agents/foe_tool.py`
- `backend/agents/dm_agent.py`
- `backend/scripts/read_bestiary.py`
- `backend/scripts/reconcile_solo.py`
- `evals/solo-13th-age.yaml`
- `tests/test_system/test_monsters.py`
- `tests/test_scripts/test_read_bestiary.py`
- `tests/test_agents/test_foe_tool.py`
- `tests/test_campaign/test_battle.py`
- `tests/test_scripts/test_reconcile_solo.py`
- `docs/design-map.md`

## Assumptions and open questions

- The drafts may change before print; the reader is re-run on the final book, and the coverage report shows what moved.
- Immediate saves for Seth's hero are rolled by the one roller and logged; whether Seth rolls them himself in the tray is an M3 screen question.
- Monsters don't add the escalation die unless their stat block says so ("Escalator").
- M4's battle state file name is assumed to be `backend/campaign/battle.py`; piece 3 follows whatever M4 names it.
- Other bestiaries, 5e monsters and a custom-monster builder are parked.
