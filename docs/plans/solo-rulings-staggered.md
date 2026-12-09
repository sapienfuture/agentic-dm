# Plan: mark DM rulings and show staggered on the Solo screen

Date: 2026-12-08. Goal: the Solo screen shows the "invented" mark on a ruling the AI DM makes up, and ⚠ STAGGERED when the hero is at half HP or less. One PR, stacked on PR 65. Deeper prompt: ran (automatic). Plan doc: https://claude.ai/artifact/Pj8F4Z3w6fCyYEC3Umfaig

## Locked decisions (Seth, 2026-12-08)
- AI DM narration: plain voice; book block only for verified quotes; invented block only for rulings with no book behind them.
- Game moments: size and weight only, never color.
- Plan both items now (card, 23:18 UTC); approved and build now (card, 23:20 UTC).

## Approach
1. **Rulings come from a tool, not from guessing the prose.** The DM gets a `make_ruling` tool (ruling text plus a one-line reason). Each call becomes a structured `rulings` list on the DM's reply and the solo turn, as verified quotes became `quotes` in PR 65. The screen draws the invented block only from that list. The DM prompt says to call it whenever it sets a DC, a consequence or a rule the books don't cover, and never to present a ruling as the book.
   - Rejected: inline tags parsed from the text (leak into prose, unchecked); a second model pass classifying sentences (a model call per turn, silent errors).
2. **Staggered comes from the 13th Age module.** Add `status_labels(sheet)` to the GameSystem protocol. 13th Age returns "staggered" when current HP is above 0 and at or below half of max HP; D&D 5e returns nothing. The character state the screen reads carries the labels; the screen shows each as ⚠ plus the word, in ink, never a field name.

## Start from
- PR 65's `backend/agents/checks.py` `verified_quotes` and the `quotes` field on DMResponse and the solo turn.
- `backend/agents/solo_gm.py`, `roll_tool.py`, `sheet_tool.py` (tool shape), the DM prompt in `backend/agents/prompts/` and the system's `DM_PROMPT`.
- `backend/system/__init__.py` (GameSystem), `backend/system/thirteenth_age.py` (hp_current, hp_max), `backend/system/dnd5e.py`.
- `web/src/components/solo/SoloChat.tsx`, `SheetPanel.tsx`, `web/src/lib/solo.ts`.
- Staggered rule: 13th Age 2e Heroes' Handbook, combat chapter (cite the section in a comment, never quote it).

## Done when
- Pytest against the real test Neo4j, red then green: a scripted fake-model turn calling `make_ruling` yields one `rulings` entry on the reply and the saved solo turn; a turn without it yields none.
- Pytest on `status_labels`: 13th Age "staggered" at 17/34 and 1/34, nothing at 18/34 or 0; 5e nothing.
- Vitest: the invented block renders only from `rulings`; ⚠ STAGGERED only from the labels, in ink, never a source color or gold.
- dm-design-review Mode 2 re-run: the promise score rises from 7; before and after in the PR.
- Rules eval `eval_retrieval --compare` before and after (CI's SRD job); any drop blocks.
- Skeptic review of the diff with no blocker left; CI green on head.

## Wrong if
- A ruling is drawn as the book, or narration as a ruling.
- The screen names a 13th Age field or decides staggered itself.
- The DM turn gains a model call.

## Game system
13th Age 2e first (`thirteenth_age.py`); D&D 5e implements the same call and returns nothing. The ruling tool names no system.

## Time box
None: not an experiment.

## Steps that need a go
None in the build (fake model in tests, no deploys, no secrets). A live check on Seth's sign-in is a separate cost card. Merge needs Seth's merge card.

## Design map
No new link. Rows touched: N2 solo DM (new tool, reply field), N8 game system (`status_labels`), N3 campaign memory (saved turn carries `rulings`), N6 play screen. agents -> system and agents -> campaign already exist.

## Files
- `backend/agents/ruling_tool.py`
- `backend/agents/dm_agent.py`
- `backend/agents/solo_gm.py`
- `backend/agents/prompts/` (the DM prompt that lists tools)
- `backend/campaign/solo_log.py`
- `backend/system/__init__.py`
- `backend/system/thirteenth_age.py`
- `backend/system/dnd5e.py`
- `backend/api/routes/table.py` (labels on the character state)
- `tests/test_agents/`, `tests/test_system/`, `tests/test_campaign/test_solo_log.py`
- `web/src/lib/solo.ts`, `web/src/components/solo/SoloChat.tsx`, `web/src/components/solo/SheetPanel.tsx` and their tests

## Assumptions and open questions
- One PR, one Opus builder (DM agent change, skeptic required).
- A ruling is shown, not saved as a house rule; keeping rulings across sessions is a separate idea.
