# Design map

Related: [Roadmap](plans/roadmap.md), [Constraints](../CONSTRAINTS.md)

This file owns the links between backend areas. `tests/test_design/test_design_map.py` reads every static import in `backend/` (function-level and relative ones too) and fails when the code and this file disagree: a file in no area, `shared` over its cap, a link between areas that is not listed, a new two-way pair or loop, or a listed link, pair or loop that is gone. Run `python tools/guards/guard_design_map.py` to print the graph as it stands. Imports named in strings (`importlib.import_module`, `__import__`) are not seen; `backend/` has none today.

Bar: no new link without a design reason, no new two-way pair, and loops only shrink. When a refactor removes a link, pair or loop, the test fails until this file drops it too.

Seeded from main cd1c8ce, 2026-12-08: 121 backend files, 2 two-way pairs, 5 import loops.

## Needs

| Need | What it means | Owner area | Guard test |
|---|---|---|---|
| N1 rules lookup | Quote an exact rule from Seth's own books; canon reads books only, a campaign's material is laid over it from campaign (`campaign/overlay.py`) | canon (srd, passage, lookup) | `evals/canon-questions.yaml` (adventure retrieval; a rulings eval is milestone 1) |
| N2 solo DM | Play a solo game with Claude as DM: the GM's play tools (`sheet_tool`: logged `roll`, `change_sheet`, `escalation`; `position_tool`: the battle board, where the system has one; `foe_tool`: `add_foe`, `foe_attack`, `hurt_foe`, where the system has foe rules) and `solo_gm`, which rebuilds the GM from the saved log and tells it the board, a line of guidance for each foe role on it, and each foe's hit points and attacks; routes in `api/routes/solo.py` | agents, api | `tests/test_agents/test_sheet_tool.py`, `tests/test_api/test_solo_routes.py`, `tests/test_agents/test_position_tool.py`, `tests/test_agents/test_foe_tool.py`, `tests/test_campaign/test_solo_scene.py` (the scripted scene, battle and tactics, `evals/solo-13th-age*.yaml`), `tests/test_campaign/test_solo_monsters_scene.py` (the scripted battle against invented foes, with planted bad replies) |
| N3 campaign memory | Sessions, characters and each character's sheet change log, the solo play log (`solo_log`: turns, rolls, battles; `battle`: combatants, engagement and moves, rebuilt from the log; `foes`: stat blocks, hit points and mob pools, and foe attacks resolved by code; `solo_changes`: sheet changes, accept, reject, undo; `solo_reconcile`: the GM's words against the roll log, the sheet, the board and the foes, each foe attack against its own roll, and the foe tactics count), what was told | campaign | `tests/test_campaign` |
| N4 book to canon | Turn a book into searchable canon | canon | `tests/test_canon` |
| N5 who sees what | Who may see or change what (DM, player, owner) | access | `tests/test_player`, `tests/test_api/test_campaign_ownership.py` (partial) |
| N6 play screen | Chat, sheet, dice, map; solo route `web/src/app/c/[campaign]/solo` with `components/solo/` and `lib/solo.ts` | web, through api | web vitest, `web/scripts/design-map.test.mjs` |
| N7 typed transcript | Read a typed transcript | transcript | `tests/test_transcript` |
| N8 game system | Game-system rules in one place; a campaign names its system: 13th Age 2e and D&D 5e, each with its sheet fields and conditions | system (registry `get_system`; `dnd5e`, `thirteenth_age`: rule documents, editions, sheet fields, conditions, play rules (`ESCALATION`, `needs_ok`); positioning where a system has a board (`PositionSystem`: `POSITIONING` range words, `ROLES`, `INTENTS`; 13th Age only); `sheet`: checks and stores sheet values; `dice`: the one roller, used by the GM and the tray alike; `thirteenth_age_bestiary_*`: reads the GM's Guide bestiary and merges hand-typed monsters; foe rules where a system has them (`FoeSystem`: resolving an attack and its triggers, the hero's defense, sheet changes, hit points and mob pools, limited uses, auditing a logged attack; `thirteenth_age_monsters`; 13th Age only)) | `tests/test_system` |
| Model calls | One place the AI model is called | model (`backend/model/`, the only code that imports `anthropic`, `claude_agent_sdk` or `openai`) | `tests/test_design/test_model_front_door.py`, `tests/test_model` |
| N9 live speech | Hear the table: speech to text on this computer, with speaker labels; the engine is chosen in settings, local first | speech (`backend/speech/`, the only code that imports `whisperlivekit`, `mlx_whisper`, `faster_whisper` or `deepgram`) | `tests/test_speech`, `tests/test_design/test_speech_front_door.py` |
| Frozen | Lab, homebrew generation, player app, maps, portraits, accounts, Discord | where they are | kept, not extended |

## Areas

First match wins. `api` and `scripts` are composition roots: they wire the areas together, so their own imports are not counted (imports into them are). `shared` catches anything no other rule names, and its cap holds it at today's size.

```design-map:areas
scripts: backend/scripts/*
access: backend/player/* backend/campaign/access.py backend/campaign/ownership.py backend/campaign/roles.py backend/campaign/identity.py backend/api/auth.py backend/api/accounts.py
api: backend/api/*
agents: backend/agents/*
model: backend/model/*
campaign: backend/campaign/*
canon: backend/canon/*
transcript: backend/transcript/*
speech: backend/speech/*
system: backend/system/*
core: backend/core/* backend/graph/*
shared: *
root api scripts
cap shared 1
```

## Links

```design-map:links
agents -> campaign, canon, core, model, system
campaign -> access, canon, core, system
canon -> core, model
model -> core
speech -> core
access -> campaign, canon, core
system -> canon
```

## Two-way pairs

Each line says how the pair would be undone.

```design-map:two-way
access campaign   # access->campaign: player/reader imports campaign.sessions (inside reveal); campaign->access: campaign/maps.reveal imports player.reader to write the grant. D4c merged and the pair stands. Undone by moving the grant out of maps.reveal into its caller api/routes/table.py (a composition root), so campaign stops importing player; waits for milestone 2 because table.py is in its Files list
```

## Loops

File-level import cycles, shrink-only. A loop that loses a member is rewritten here; a new loop or a new member fails. A package `__init__` that re-exports its own modules counts, because Python runs it on every import from that package. Type-only imports (under `if TYPE_CHECKING:`) count too, as design coupling, so a loop listed here may not fail at runtime. The check compares membership: a new import between files already in one listed loop passes.

```design-map:loops
core/__init__ core/database
transcript/__init__ transcript/parser
```

## web/

One rule: screens (`src/app`) import components and lib, components import lib, and lib imports neither. No loops. `web/scripts/design-map.test.mjs` checks it.
