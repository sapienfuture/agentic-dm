# agentic-dm fork roadmap

Date: 2026-12-08. Living version: https://claude.ai/artifact/MLE1zNnKCVYXKFZFriitZo

First goal: a solo D&D game on Seth's computer where Claude is the DM, rules come word for word from his own D&D Beyond books, and the screen shows chat, character sheet, dice and map.

Deeper prompt: ran

## Locked decisions (Seth, 2026-12-08)

- Play modes: in person, Discord, and solo, all of them eventually.
- First to build: a solo game with the AI as DM. No audio needed.
- Rules source: Seth's own D&D Beyond books, pulled by `backend/scripts/harvest_ddb.py` into gitignored `data/ddb/`. Book text is never committed; the repo is public.
- DM AI: Claude, replacing OpenAI's gpt-4o-mini and gpt-4o.
- Solo screen: narration chat, character sheet, dice the DM must respect, and maps.
- Hosting: Seth's computer only. Cloud (Railway) is decided when Discord work starts.
- Step 0 cleanup: correct the README, remove the old `frontend/` app, add ruff to CI.
- Out of scope for now: live audio, speaker ID, the in-person and Discord co-pilots, AI portraits, finishing Curse of Strahd canon loading.

## Milestones

| # | Milestone | What ships | Done when |
| --- | --- | --- | --- |
| 0 | Cleanup | README matches the code; `frontend/` removed; ruff runs in CI | CI green with ruff on; no README claim points at missing code |
| 1 | Your books, rules answers | Harvest Seth's core D&D Beyond books locally; a rules lookup (spell, condition, action, item) returning the exact passage and its source | A rules eval set written from the books before testing, answers stored as section ids; baseline recorded; a test proves every quote is a verbatim slice |
| 2 | Claude as DM | DM agent on Claude with the same graph, homebrew and dice tools; rules lookup as a tool | Existing agent tests pass on Claude; a scripted solo scene where every rules claim cites a passage |
| 3 | Solo play screen | DM chat moves from the Lab into Play beside the Party sheet and a dice tray; rolls are real; HP and conditions change only through the sheet | In a 30-minute solo test session, every roll and HP change in chat matches the sheet's log |
| 4 | Maps in solo play | The DM uses maps and pins for places and combat positions | The DM's description of where things are matches the pins in a test scene |

Design guard for other game systems: game-system specifics (rule books, sheet fields, conditions, dice) live in one place per system; each campaign names its system. 13th Age 2e comes first and D&D 5e second; add no others.

## After the solo game

- Discord co-pilot (decide hosting here)
- In-person co-pilot: room mic, streaming speech-to-text, speaker ID
- Automatic rulings from the transcript
- Other D&D-like game systems
