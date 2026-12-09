# Plan: the DM searches the rules in rule terms

Date: 2026-12-09. Thread: "Plan DM rewriting rules questions". Goal: lift rules lookup in play by having the DM (Claude), which already writes every `lookup_rule` search, write it in the game's own rule terms, and prove it with a recorded Claude pass scored against the 13th Age and SRD baselines.

Deeper prompt: ran (automatic mode).

## Locked decisions (Seth, 2026-12-09)

- "1" on the coordinator's list: plan the DM rewriting questions into rule terms now, build after.
- Approach: better DM search words, no extra call (card, 07:48 UTC).
- Build now (card, 19:56 UTC).
- Paid measuring passes: OK for up to 3 Sonnet passes over the 101 questions, about $3 in all (card, 07:49 UTC). If `--estimate` comes out above $3, or a 4th pass is wanted, that needs a new card.
- The passes run on Seth's Claude plan, not an API key (Seth asked 19:55). The front door's default `model_auth` is `subscription`, which means the Agent SDK signed in with his plan, so there's no API bill. The $3 is only what it would cost by API. They run on his Mac, where he is signed in and the 13th Age books live. The recorder prints which auth it is using and stops if that's `api_key`, unless `--allow-api` is passed.

## What the code shows

- `backend/agents/rules_tool.py`: the DM calls `lookup_rule` with one `question` string **it writes itself**. The only guidance is the schema line "The rule asked about, in plain words." The prompt (`backend/agents/prompts/assistant.py`) says to call it for every rules question but says nothing about wording.
- `eval_retrieval` feeds the player's raw wording straight to `CanonRetriever`. So 40% first hit (13th Age) and 24% (SRD practice) measure a path play never uses. Nobody has measured the searches the DM actually sends.
- PR 30's lesson: player wording varies too much for a hand-written phrase table. Stemming, name cleanup and heading tweaks gave little.
- Model settings: `model_dm` = claude-sonnet-5-5, `model_helper` = claude-haiku-5-5 (`backend/core/config.py`); default auth is the subscription.

## Chosen approach (one PR, stacked on PR 139)

1. **Search guidance, written once.** `lookup_rule` takes `searches`: 1 to 3 short searches (a few words each) in the system's own rule terms. It keeps `question` as an accepted alias so old saved logs and tests don't break. The tool and argument descriptions tell the DM: name the rule, not the situation ("disengage, opportunity attack", not "can I hit him when he runs"), and use this system's terms. The system's name comes from `backend/system`. No term list per system, since that is the phrase table again.
2. **One merge.** The handler runs each search through the same per-book retrievers and interleaves by rank, dropping repeats. This is the same rule it already uses across books. The merge is a function in `rules_tool.py` that the eval calls too, so the eval scores exactly what play does.
3. **Recorder script** `backend/scripts/record_rule_searches.py`: for each question in a set, it asks `model_dm` once, with the real DM system prompt and the real `lookup_rule` tool definition (imported, never copied), to make its first `lookup_rule` call. It records only the searches and never runs a lookup. Output is `evals/rule-searches/<set>-<label>.yaml`: question id to searches, plus model and wording hash. It has `--estimate` (tokens and dollars from `backend/core/pricing.yaml`), which runs before any paid pass. Claude never sees gold ids or book text.
4. **Scoring.** `eval_retrieval --searches FILE` scores a recorded file through that merge. It is free and deterministic, and `--save`, `--compare` and timing work as today. Timing counts all searches of a question together, because that is the real lookup time.
5. **Passes (paid, on Seth's card):** A, today's wording, saved as the "DM path, before" baseline; B, the new wording; C, a repeat of B to measure noise. Each pass covers 101 questions (13th Age 40, SRD 44, practice 17).
6. **CI guard (free):** the SRD and practice recorded files (B) are scored in the rules-eval job against their saved baselines with `--check`, so a later retriever change can't quietly break the DM path. The 13th Age file is scored only on Seth's Mac.

Rejected:
- A separate Haiku rewrite call before every lookup: about 0.5–1 s and a small cost per lookup, for what the DM's own call already does. Revisit only if the co-pilot (in-person) needs lookups without the DM.
- A per-system list of rule terms in the prompt: PR 30 showed lists don't keep up with wording.
- Changing the retriever: that's the reranker thread's area.

## Start from

- `backend/agents/rules_tool.py`, `backend/agents/prompts/assistant.py`, `backend/agents/dm_agent.py` (how the tool and prompt are built)
- `backend/model/front.py` (one call through the front door; no SDK import outside `backend/model/`)
- `backend/scripts/eval_retrieval.py`, `backend/core/pricing.yaml`
- `evals/rules-questions-13th-age.yaml`, `evals/rules-questions.yaml`, `evals/rules-practice.yaml`
- `evals/baselines/13th-age-blended.json`, `rules-first-hit-blended.json`, `rules-practice-first-hit.json`, as re-saved by the reranker PR
- `.github/workflows/ci.yml` rules-eval job

## Done when

- Tests first, against the real test Neo4j on 7688 (fake model backend), red before and green after:
  - `searches` with three entries returns the merged passages without repeats;
  - the old `question` argument still works;
  - the recorder writes ids and searches only, and fails loudly on a reply with no `lookup_rule` call;
  - `--searches` scoring matches the tool's merge.
- `record_rule_searches --estimate` prints the cost before any paid pass, and its numbers go on Seth's card.
- **SRD, CI (held-out proof):** pass B's practice-set first hit beats both the raw 24% and pass A. The main SRD set holds or rises against pass A. The CI budget holds for the multi-search lookup (main's CI budget: 0.3 s median and 1.0 s slowest today).
- **13th Age, Seth's Mac:** pass B first hit is at least 10 points over pass A on the same retriever, and C is within 5 points of B (otherwise the gain is noise). Before and after go in the PR body via `--compare`.
- No book text in any committed file. Recorded searches are Claude's words and are capped at 12 words each by the recorder.

## Game system

Serves 13th Age 2e first and D&D 5e second. The wording guidance is shared and names the system from the campaign's system module. Nothing system-specific is added outside `backend/system`.

## Time box

Target +10 points first hit on 13th Age. Three passes at most (A, B, C), so there is no room for a wording revision inside this go. If it stalls, hand back the honest scores with options; don't tune further.

## Wrong if

- The DM path scores no better than raw wording: then the DM already writes good searches, and the gap is ranking, not wording.
- Any SRD first hit drops versus pass A.
- Multi-search lookups break the speed budget.
- A quote stops being a verbatim slice (the tool's passages are unchanged, so this would be a bug).
- C differs from B by more than 5 points.

## Steps that need a go

- The paid recorder passes: approved up to 3 passes and about $3. Anything over that needs a new card with the `--estimate` numbers, "Not yet" first.
- If three searches push the median past the budget, a budget change is its own card. Otherwise the cap drops to 2 searches.
- Nothing else: no deploy, no data delete, no book text.

## Design map

Rows: N1 rules lookup (eval only, no canon code change) and N2 solo DM (agents: `rules_tool`, prompt). No new link: agents already import canon, model and system; scripts is a composition root. No coupling removed.

## Files

- `backend/agents/rules_tool.py`
- `backend/agents/prompts/assistant.py`
- `backend/scripts/record_rule_searches.py`
- `backend/scripts/eval_retrieval.py`
- `evals/rule-searches/` (recorded searches: ids and Claude's words only)
- `evals/baselines/` (DM-path baselines, before and after) and `evals/baselines/README.md`
- `.github/workflows/ci.yml` (score the SRD and practice search files)
- `tests/test_agents/test_rules_tool.py`, `tests/test_scripts/test_record_rule_searches.py`

## Assumptions and open questions

- The reranker (PR 140) is on main. **Build stacked on PR 139** ("Grade no-answer rules questions separately", green, not yet merged, branch `claude/project-thread-ney602`), because it changes `eval_retrieval.py` and the baselines. When 139 lands, the merge desk brings main in.
- The recorder asks for the DM's first call on a bare question with no scene. Play has a scene, so real searches may be a little better or worse. The solo flow sweep can spot-check this.
- If the subscription backend can't stop at the first tool call, the recorder uses a stub tool that records and returns an empty result.
- Pricing is from `pricing.yaml` (read 2026-12-08, not yet confirmed by a person).
