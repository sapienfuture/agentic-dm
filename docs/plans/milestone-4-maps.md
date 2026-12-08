# Milestone 4 plan: maps in solo play (13th Age first)

Date: 2026-12-08. Living version: https://claude.ai/artifact/JjPtQpzxAXUgKozdJYvqhq

Goal: in a solo 13th Age 2e battle, the GM tracks where everyone stands (engaged with whom, nearby, far away) as saved positions it changes only through a tool, the Solo screen draws them, and the place map of the current location sits behind it.

Deeper prompt: ran. A tactical-RPG designer and a referee would insist that positions live in one saved record the GM changes only by tool, like HP in milestone 3, so the narration can be checked against it. They'd start from the existing maps code, the milestone 3 play log and the Heroes' Handbook positioning rules, not the old battlemap, which is gone.

## Locked decisions (Seth, 2026-12-08)

- Approach: a position board plus place maps (card, 20:08 UTC). Plan approved, build after milestone 3 (card, 20:10 UTC). Battles show engaged, nearby and far-away groups that the GM moves by tool; uploaded place maps sit behind it for "where are we".
- Foe tactics join piece 1 (card, 20:15 UTC): each combatant has a role, each foe turn logs an intent before its move, and tactics scenarios measure it from the log.
- Builds after milestone 3 lands, on Seth's "Build now".
- Standing rules: game-system specifics live in the system module, and a campaign names its system. 13th Age 2e first, 5e second. Book text, including the 13th Age PDFs, is never committed.

## Chosen approach and why

13th Age measures distance in three steps, not squares: engaged (in melee with a named foe), nearby (one move away) and far away (two moves). Leaving engagement takes a disengage check. A board that speaks the same three words lets a script check every position the GM narrates.

- **System declares positioning.** The `GameSystem` protocol gains `POSITIONING`: the range words in order (13th Age: engaged, nearby, far away), whether engagement is a link between two combatants, and which moves need a roll (13th Age: leaving engagement needs a disengage check). 5e declares none for now, so its Solo screen shows no board.
- **Positions are battle state in the play log.** Milestone 3's battle start, rounds and end gain combatants and moves. Each combatant has a range from the hero and the list of combatants it is engaged with. Nothing about position goes on the sheet. A restart rebuilds the board from the log.
- **One GM tool, `position`.** It adds a combatant at a range, engages two combatants, disengages one (naming the logged disengage roll), or moves one to another range. It validates against the system's declaration and refuses anything else, leaving the log untouched. An intercept is an engage move made out of turn.
- **Scene and place map.** A second tool, `set_scene`, names the location the hero is at, from the campaign's existing locations. The Solo screen shows that location's map with only revealed pins (the player view in `backend/campaign/maps.py`). The GM may turn a pin face up with the existing `maps.reveal`, so what the hero has found shows on the map. No new pin code.
- **Foe tactics.** The system module also declares combatant roles (13th Age: archer, blocker, caster, leader, spoiler, troop, wrecker, mook) and the foe intents (engage, hold back, intercept, retreat). Adding a combatant names its role and whether it flees once bloodied. On each foe turn the GM must log an intent for that foe before its move, through the `position` tool. The GM's prompt carries one line of guidance per role, written in game terms, never book text. A bland round shows up in the log as every foe choosing "engage".
- **Reconcile check grows.** `reconcile_solo.py` also checks position claims. When a GM reply names a combatant with a range word or "engaged with", that must match the log at that turn. A disengage move with no logged roll is a mismatch.

Rejected:

- Creature pins dragged on a map picture: can't tell engaged from nearby, so narration can't be checked.
- A text list of positions only: cheaper, but loses the place maps Seth already has.
- A 5e square grid now: 13th Age doesn't use one, and it's parked.

## Start from

- `backend/campaign/maps.py`: maps attached to a LOCATION, pins as fractions of the image, born hidden, `PINS_PLAYER` (revealed only), `reveal` (also writes the table's knowledge grant). Routes in `backend/api/routes/table.py` under `/maps`.
- `web/src/app/c/[campaign]/maps/page.tsx` and `m/[id]/page.tsx`: today's map list and map view with pins.
- Milestone 3's plan, `docs/plans/milestone-3-solo-screen.md`: the solo log (turns, rolls, sheet changes, battle start, rounds and end), `/api/solo`, the `escalation` tool, `web/src/lib/solo.ts`, `reconcile_solo.py` and `evals/solo-13th-age.yaml`. Milestone 4 builds on these names; if milestone 3's build changes them, follow the build.
- Milestone 2's system module (`backend/system/__init__.py`, `thirteenth_age.py`, `dice.py`) and DM tool loop.
- Seth's 13th Age 2e Heroes' Handbook draft in project files: the combat chapter's engaged, nearby, far away, disengage and intercept rules. Read locally for terms and numbers only, never committed.
- No grid battlemap exists in the code. PLAN.md's "Phase 7 battlemap" is out of date.

## Pieces and order

Three PRs, each test-first with the red run in the PR. None starts before milestone 3's pieces 1 and 2 merge.

1. **Positions and the GM tool** (Opus builder, skeptic review; it touches the GM agent). Add `POSITIONING` to the protocol, declare it in `thirteenth_age.py` (5e: none). Add combatants and moves to the solo log's battle state. Add the `position` tool. Add roles and intents to the declaration, the log and the tool, and the per-role prompt lines. Extend `reconcile_solo.py` with position checks and add a scripted battle, `evals/solo-13th-age-battle.yaml`. Add five tactics scenarios, `evals/solo-13th-age-tactics.yaml` (for example the hero charging the archers past a blocker, a bloodied foe set to flee), and a counter in `reconcile_solo.py` that scores them from the log.
2. **Scene and place map** (Opus builder, skeptic review; it reveals pins, which is player visibility). Add the scene to the solo log, the `set_scene` tool, and a GM reveal through the existing `maps.reveal`. Add `/api/solo` reads for the scene map with revealed pins only.
3. **Board on the Solo screen** (Sonnet builder). A position board (the hero in the middle, engaged foes beside them, nearby and far-away rings) drawn from the system's declaration, and a scene map panel. Calls go in `web/src/lib/solo.ts`. It can start once piece 1 merges, against piece 2's agreed request shapes.

## Done when

- A test fails before piece 1 and passes after: the `position` tool engages, disengages and moves combatants in the log, and a refused move (a range word the system doesn't have, a disengage with no roll, an unknown combatant) leaves the log untouched.
- A restart test: stop mid-battle, start again, and the board returns every combatant at the same range and engagement.
- `reconcile_solo.py` passes in CI on the scripted battle with the fake model (about 10 turns: three foes, archers far away, a failed then a successful disengage, an intercept). It is shown failing on two planted bad replies: a foe called "far away" while the log has it engaged, and a disengage with no roll.
- A test fails before piece 1 and passes after: a foe move with no logged intent is refused, and a combatant with a role the system doesn't declare is refused.
- The tactics counts, read from the log, not judged: across the five scenarios the blocker intercepts a hero charging the archers at least 4 of 5 times, archers never engage by choice, and a foe set to flee retreats once bloodied. CI checks the counter on fake-model scripts, including a planted bland script that fails. The live counts come from a run on Seth's go.
- The import test from milestone 3 also covers range words: "engaged", "nearby" and "far away" appear in no screen or agent file, only in `backend/system/`.
- A visibility test for piece 2: the scene map route never returns a hidden pin, whatever the arguments.
- Vitest: the board draws from the 13th Age declaration, and a 5e campaign shows no board.
- Seth's live solo battle (the roadmap's bar): the reconcile check reports zero position mismatches.

## Wrong if

- The board shows a position the log doesn't have, or the GM narrates a position it never set.
- A combatant leaves engagement with no disengage roll in the log.
- The scene map shows a pin Seth hasn't found.
- A range word appears in a screen or agent file.
- Foes all walk up and hit the hero: every intent is "engage" whatever the role.
- A 5e page or test changes behaviour.

## Steps that need Seth's go

- The live tactics scenarios: part of the same run and card.
- The live solo battle: a card first with the estimate (free on his Claude plan; the API-key cost shown too). "Not yet" comes first.
- Each merge, on his word for that PR at its head with CI green.
- No change to who may see or reveal a pin: the GM reveals through the existing function and rule. A change to that is its own card.
- Nothing from the 13th Age PDFs goes in git. Range words and rule names are game terms, not book text.

## Design map

- N6 play screen: gains the position board and scene map in `web/src/components/solo/`. The web rule holds, so no new web link.
- N8 game system: `system` gains positioning.
- N3 campaign memory: the solo log gains combatants, moves and the scene.
- N2 solo DM: gains the `position` and `set_scene` tools and the per-role guidance.
- Frozen row: maps leave "frozen" for solo use only: the scene panel reads and the GM reveals through the existing `campaign/maps.py`. Nothing new in its table routes.
- No new link. `agents -> campaign` exists; `campaign -> system` arrives with milestone 3. The `access campaign` pair stays as it is (the GM's reveal calls the same `maps.reveal`), and its undo note is unchanged.

## Files

- `backend/system/__init__.py`
- `backend/system/thirteenth_age.py`
- `backend/system/dnd5e.py`
- `backend/campaign/solo_log.py`
- `backend/agents/position_tool.py`
- `backend/agents/scene_tool.py`
- `backend/agents/dm_agent.py`
- `backend/api/routes/solo.py`
- `backend/scripts/reconcile_solo.py`
- `evals/solo-13th-age-battle.yaml`
- `evals/solo-13th-age-tactics.yaml`
- `backend/agents/prompts/`
- `tests/test_system/test_positioning.py`
- `tests/test_campaign/test_solo_positions.py`
- `tests/test_agents/test_position_tool.py`
- `tests/test_agents/test_scene_tool.py`
- `tests/test_api/test_solo_scene.py`
- `tests/test_design/test_system_terms.py`
- `tests/test_scripts/test_reconcile_solo.py`
- `web/src/app/c/[campaign]/solo/page.tsx`
- `web/src/components/solo/PositionBoard.tsx`
- `web/src/components/solo/SceneMap.tsx`
- `web/src/lib/solo.ts`
- `docs/design-map.md`

## Assumptions and open questions

- Ranges are measured from the hero. With one hero in solo play that is enough; with a party later, ranges become per pair.
- GM position moves apply straight away, like milestone 3's sheet changes. If Seth picks "wait for my tap" for sheet changes in milestone 3, positions follow the same answer.
- 5e gets no board in this milestone. 5e positioning (zones or a grid) is a later choice.
- Maps are images Seth uploads. AI-drawn maps and fog of war are parked.
- The reconcile position check matches range words and combatant names in plain text. A GM reply that hides a position in unusual wording can slip past; the scripted battle sets the floor.
- Monster stat blocks with triggered abilities ("natural even hit", escalation-scaled specials) are parked. Roles and intents work without them.
- Five scenarios is a small sample: 4 of 5 is a floor to catch bland play, not a precise rate.
- The live battle counts against Seth's Claude plan limits.
