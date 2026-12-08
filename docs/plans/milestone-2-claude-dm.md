# Milestone 2 plan: Claude as the DM

Date: 2026-12-08. Living version: https://claude.ai/artifact/LZH7q2YAe63nbjoUYMkfDp

Goal: the solo DM runs on Claude, through one model module, on Seth's own Claude plan by default. It looks rules up itself and cites the exact passage, says plainly when his books don't cover a rule, and never makes up a dice roll.

Deeper prompt: ran

## Revised 2026-12-08: 13th Age 2e first

Seth chose "13th Age first for solo play" (19:29). The front door (PR 1) is unchanged. Everything after it is re-planned around 13th Age 2e, with 5e still supported but second. Where this section differs from the sections below, this section wins.

**The books.** Seth's two 13th Age 2e books (Heroes' Handbook, 344 pages; Gamemaster's Guide, 248 pages; May 2025 drafts) extract cleanly as text with clear heading fonts (MasonSerifOT-Bold 24/22, WarnockPro-Bold 14/12, body WarnockPro-Regular 9), so the SRD's no-model reader approach works. Their mechanics are Open Game Content, but the books are copyrighted: they stay in project files and on Seth's machine (gitignored `data/`), never in git. CI can't have them, so the 13th Age rules eval runs on Seth's machine and in builder sessions, not in CI.

**Split with milestone 3** (agreed with the M3 planning thread). M2 owns the model front door, the DM tool loop, the rules-lookup tool, the 13th Age book reader, the one dice roller, and "a campaign names its system". M3 owns the sheet fields each system declares, the play log, the DM's one tool for HP, conditions, recoveries and power uses, the escalation die as battle state, and the screen.

**System interface** (shared with M3): `backend/system/__init__.py` holds a `GameSystem` protocol and `get_system(key)`, with keys `dnd5e` and `13th-age-2e`; `campaign.system` holds the key, and existing campaigns default to `dnd5e`. `backend/system/dnd5e.py` and `backend/system/thirteenth_age.py` each set `KEY`, `NAME`, `RULE_DOCUMENTS` and `edition_label()`. `backend/system/dice.py` is the one roller: `roll(expression, *, rng=None) -> Roll(expression, dice: tuple[Die(sides, value, kept)], modifier, total)`, with notation `NdM`, `+/-K`, `kh`/`kl`, and several terms.

**Pieces, in order:**

1. **Front door** (running, unchanged).
2. **Game systems** (Sonnet, alongside PR 1): the interface, the registry, `dice.py`, 5e behind the interface, a 13th Age 2e module, and `campaign.system`. `roll_dice` in `backend/agents/tools.py` is replaced by `dice.roll`.
3. **13th Age rules lookup** (Sonnet): a reader for both books (DocSpecs measured from the fonts) that loads classes, powers, spells, monsters and rules as sections with stable ids; about 40 eval questions written from the books before tuning, gold as section ids only; tuned to the bar.
4. **DM on Claude** (Opus): as below, but system-neutral. The rules-lookup tool searches only the campaign's system books, the roll tool uses `dice.roll`, and the prompt is per system. The citation and roll checks are unchanged.
5. **Scripted solo scene in 13th Age** (Sonnet): about 20 turns, with rules turns gold as 13th Age section ids, and a few turns outside these two books that should get "not in your books". The live run happens on Seth's go.

**Done when, added:** the 13th Age eval's first passage is right for at least 85% of questions on Seth's machine, recorded as the baseline, and a corpus test blocks any drop locally. 5e's CI eval holds at 84.1%.

**Depends on:** the rules-reader fixes (thread "Improve the rules reader": english analyzer, a "not in your books" cutoff, per-system `RULE_PHRASES`, lookup timing budgets) land before PR 3. PR 3 adds 13th Age's own `RULE_PHRASES` and calibrates the cutoff on its eval. PR 4's "not in your books" rule leans on that cutoff.

**Watch for:** these are drafts. With the final PDFs, the reader is re-measured and the eval re-run, and section ids may shift.

## Locked decisions (Seth, 2026-12-08)

- Scope: every text-generating AI call moves to Claude through one model module. That covers the DM agent, the homebrew generator, the canon context builder, the Lab routes and the measuring scripts. OpenAI stays only for portraits (frozen, and Claude makes no images) and PDF vision transcription, but even those calls go through the same module.
- Models: Sonnet 5.5 runs the DM and Haiku 5.5 runs the helper jobs. Both are settings, never inline names.
- Sign-in: both paths are built. Seth's Claude subscription is the default (the Agent SDK signed in with his plan, personal local use). An API key can be switched on in settings; it is needed later when other players join on Discord, where a subscription login is not allowed.
- Rules the books don't cover: the DM says the rule isn't in his books and lets him rule. It never states a rule from memory.
- Proof: CI tests against a stand-in Claude on every PR, at no cost. One live run of a scripted solo scene happens on Seth's go.
- Standing rules: game-system specifics live in one place (`backend/system/dnd5e.py`); D&D 5e is the only system; quotes are verbatim slices; eval gold is section ids.

## Chosen approach and why

Build the front door first, then move the DM through it. A new `backend/model/` module is the only code that imports `anthropic`, `claude_agent_sdk` or `openai`. It offers a few calls by job (`dm`, `helper`, `image`, `vision`): a text call with optional tools, which runs the tool loop itself, and the image and vision calls. Each text call picks a backend from settings:

- **subscription** (default): `claude-agent-sdk`, with the DM's tools served as an in-process tool server. Claude Code's built-in tools (shell, files, web, and so on) are switched off, so the DM can reach only its own tools.
- **api_key**: the `anthropic` SDK's Messages API, with prompt caching on the system prompt.
- **fake**: a scripted stand-in for tests and CI.

Usage and cost come back the same way from every backend into `core/pricing.py`.

The DM agent then sends provider-neutral tool definitions (name, description, JSON schema, handler) and gets back text plus a record of the tool calls, so it no longer knows any provider's message shape. Two new tools join the graph and homebrew tools:

- `lookup_rule`: returns the top passages from the M1 rules lookup, each with its section id, edition label and verbatim text.
- `roll`: the one dice roller, which moves into the 5e module.

After each turn, two checks run over the reply. A cited section id must be one the lookup returned this turn, and any quoted words must be a verbatim slice of that section. Any roll written in the reply must match a `roll` call made this turn. A failure is logged and flagged on the turn, never hidden. The prompt line that tells the model to write rolls itself ("Roll dice transparently: [1d20+5 = 17]") goes.

Rejected:

- DM agent only: leaves 8 call sites on OpenAI and no front door.
- Subscription only, or API key only: Seth chose both.
- Live Claude in CI: his key would sit in a public repo's secrets, and every PR would cost money.
- Answering rules from memory with a label: can be confidently wrong, and the check can't catch it.

## Start from

- `backend/agents/dm_agent.py`: the tool loop in `_answer_with_tools` and the two `chat.completions.create` calls; `_check_tool_commands` (`/roll`); `roll_dice`.
- Other direct calls: `backend/agents/generator.py` (3), `backend/agents/canon_context.py`, `backend/api/routes/homebrew.py` (2 clients), `backend/api/routes/lab.py` (reaches `agent.openai`), `backend/scripts/measure_manifest.py`, `backend/scripts/measure_citations.py`, and the vision and image calls in `backend/canon/transcriber.py`, `backend/canon/page_extractor.py` and `backend/api/routes/table.py`.
- `backend/agents/tools.py:178` `roll_dice`, the only real roller; `backend/agents/prompts/assistant.py:36`, where the model is told to write rolls itself.
- `backend/core/config.py` (`openai_model` and friends), `backend/core/pricing.py` and `pricing.yaml`.
- The fakes in `tests/test_agents/test_dm_agent_canon.py` (`FakeCompletions`), which become the `fake` backend.
- The M1 rules lookup and its eval: `backend/canon/`, `evals/` (44 questions, gold as section ids, 84.1% blended first hit).
- `docs/design-map.md`, row "Model calls: none yet (milestone 2)".

## Pieces

Three PRs, one after another. Each is built test-first, with the red run shown in the PR.

1. **Front door** (Sonnet builder, Opus review). Create `backend/model/` with the subscription, API-key and fake backends and the image and vision calls. Add settings (`model_auth`, `model_dm`, `model_helper`, plus the existing image and vision models), and add Claude rows to `pricing.yaml`. Move every non-DM call site onto it (helper jobs on Haiku). Add an import test: no file outside `backend/model/` imports `openai`, `anthropic` or `claude_agent_sdk`. The test starts red, listing today's 9 files, and ends green. The design map gets a `model` area.
2. **DM on Claude** (Opus builder; this is the judgement-heavy one). Move the DM tool loop into the module. Add the `lookup_rule` and `roll` tools, with the roller moved to `backend/system/dnd5e.py`. Add the citation and roll checks, and the system-prompt rules: cite or say it's not in your books, and never write a roll. Delete `DMAgent.roll_dice` and route `/roll` through the 5e roller. Give the DM agent a narrow typed view of the retriever (the five things it uses) so it can't reach further. Existing agent tests pass on the fake backend.
3. **Scripted solo scene** (Sonnet builder). Add `evals/solo-scene.yaml`: about 20 player turns in a small test scene. Each rules turn carries its gold section ids from SRD 5.2, ids only. A few turns ask about PHB-only rules, and the expected answer is "not in your books". A few turns need rolls. Add `backend/scripts/eval_solo_scene.py` with `--estimate`, which prints the turn count, tokens and cost on each backend before it calls anything. CI tests the scorer on fake replies. The live run happens on Seth's machine, on his go.

## Done when

- The import test passes, and it failed before PR 1 with the 9 files listed.
- `uv run pytest -q` passes on the fake backend. That includes every test in `tests/test_agents`, unweakened, plus new tests for the tool loop on both real backends' message shapes (recorded shapes, no network), the citation check, the roll check, and the subscription backend's allowed-tool list being exactly the DM's tools.
- The rules eval in CI holds at or above the 84.1% baseline (retrieval code is not meant to change).
- The live solo-scene run, on Seth's go, shows these results. Every rules turn cites a gold section (target 100%; anything under 90% blocks the milestone). Every PHB-only turn says it's not in his books. Every roll in the replies matches a tool roll. Zero quotes that aren't verbatim slices.
- `docs/design-map.md` has the `model` area and its links, and the "Model calls" row names its owner and guard test.

## Wrong if

- The real DM states a rule without a citation, or cites a section the lookup didn't return.
- A reply shows a dice result that no `roll` call made.
- The subscription backend lets the DM run a shell command, read a file or browse the web.
- Any `openai` or `anthropic` import survives outside `backend/model/`, or a model name appears inline.
- Lab or homebrew behavior changes beyond the provider swap (their tests catch this).

## Steps that need Seth's go

- The live solo-scene run: first a card with the `--estimate` output (free on his plan, about $1 on an API key). "Not yet" comes first.
- Each merge, on his word for that PR at its head with CI green.
- No key goes into GitHub secrets. The API-key path is tested only with recorded shapes.

## Design map

- New area `model: backend/model/*`, owning the "Model calls" need. Its guard is the import test (`tests/test_design/test_model_front_door.py`).
- New one-way links `agents -> model` and `canon -> model` (canon's vision transcription), and `model -> core` for settings and pricing. `api` and `scripts` are composition roots and aren't counted. No two-way link is added.
- New link `agents -> system`, so the DM can use the 5e roller and rules labels. It is one-way; `system` imports nothing from `agents`.
- Coupling removed: today's direct provider imports in agents, canon, api and scripts go, guarded by the import test. The DM agent's reach into the retriever shrinks to a typed view, guarded by its type and a test that its fake retriever has only those members.
- Dice in two places (the real roller, and the model told to write rolls itself) become one roller in `system`, guarded by the roll check test.

## Files

- `backend/model/__init__.py`
- `backend/model/text.py`
- `backend/model/subscription.py`
- `backend/model/api_key.py`
- `backend/model/fake.py`
- `backend/model/media.py`
- `backend/core/config.py`
- `backend/core/pricing.py`
- `backend/core/pricing.yaml`
- `backend/agents/dm_agent.py`
- `backend/agents/tools.py`
- `backend/agents/generator.py`
- `backend/agents/canon_context.py`
- `backend/agents/rules_tool.py`
- `backend/agents/checks.py`
- `backend/agents/prompts/assistant.py`
- `backend/system/dnd5e.py`
- `backend/api/routes/homebrew.py`
- `backend/api/routes/lab.py`
- `backend/api/routes/table.py`
- `backend/api/main.py`
- `backend/canon/transcriber.py`
- `backend/canon/page_extractor.py`
- `backend/scripts/measure_manifest.py`
- `backend/scripts/measure_citations.py`
- `backend/scripts/eval_solo_scene.py`
- `evals/solo-scene.yaml`
- `tests/test_design/test_model_front_door.py`
- `tests/test_model/`
- `tests/test_agents/`
- `tests/test_system/test_dnd5e.py`
- `docs/design-map.md`
- `pyproject.toml`
- `uv.lock`

## Assumptions and open questions

- Model ids `claude-sonnet-5-5` and `claude-haiku-5-5`: the builder checks them against Anthropic's models page before setting the defaults.
- `claude-agent-sdk` (0.2.190) needs `mcp>=1.23,<3`, which fits the `mcp<2` pin. It needs Claude Code installed and signed in on Seth's machine. CI never uses it.
- The subscription backend can't fix a seed and may not honor temperature. Tests that need repeatability use the fake backend.
- Subscription turns count against Seth's plan limits, which he shares with his other Claude use.
- Cloud sessions can't download the SRD or the embedding model, so the rules eval and corpus tests run in CI and on Seth's machine.
