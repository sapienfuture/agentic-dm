# Plan: three free rules-reader fixes, with speed held

Date: 2026-12-08. Thread: "Improve the rules reader". Planned on Seth's card "Plan them now, before 13th Age". Building waits for his Build now.

Deeper prompt: ran (automatic mode).

Goal: raise rules lookup's first hit on the SRD 5.2 eval from 84% (blended) to at least 90% without making a lookup slower, and give the Claude DM a real "not in your books" signal. Everything here is free, local, and adds no model call per lookup. The milestone 2 13th Age reader (M2 PR 3) inherits all of it.

## Locked decisions (Seth, 2026-12-08)

- Plan these before the 13th Age reader, not inside it (card).
- Weigh speed as much as accuracy (typed), and measure today's speed first (typed).
- Already settled: no reranker, no bigger or paid embedding model (parked; each is slower per lookup or sends data out).

## What the evidence shows

Speed baseline, from the CI log timestamps of run 48112008945 (main be9ea67, 44 questions): about 0.13 s per lookup with names and words, about 0.15 s blended. Meaning search adds about 0.02 s, plus about 1 s to load its model once. A Claude reply takes several seconds, so lookup isn't the slow part today. Each lookup also logs a few harmless Neo4j "property or relationship type does not exist" warnings, because a books-only library has no campaign fields.

The seven questions that always miss, and why:

| Question | Gold | Cause in code |
|---|---|---|
| r39 "If I'm resistant to fire..." | resistance | The `section_text` full-text index uses the default analyzer, so there is no stemming: "resistant" never matches "Resistance". |
| r35 "runs out of water in the desert" | dehydration-hazard | The player's words aren't the book's words. Gold is not in the top 8. |
| r37 "stop a dying ally from rolling death saves" | stable | The same vocabulary gap. Gold is not in the top 8. |
| r41 "talk a hostile guard into letting us pass" | influence-action | The same vocabulary gap. |
| r18 "How much does cover add to my armor class?" | cover | An anchor ranking problem. "armor class" anchors the Armor Class entry first. |
| r43, r44 (Absorb Elements, Artificer infusions) | none | No cutoff exists, so something always comes back. The eval also scores every empty-gold question as a miss, so 2 of 44 can never pass. |

## Chosen approach (one PR, four steps, in this order)

0. **Practice set first.** `evals/rules-practice.yaml` is committed in this plan PR, before any fix is written. It has 12 answerable questions in players' words, plus 5 questions about content that isn't in the SRD. No phrase may be added to fix a practice question. It is scored before and after, as the check against overfitting to the main 44.
1. **Time every lookup.** `eval_retrieval` records wall time around each `retrieve`, prints the median and the slowest, and saves both in the run JSON. CI fails if the blended median exceeds 0.3 s or any single lookup exceeds 1 s. These are fixed budgets, about twice today's numbers, so CI noise doesn't flake them. Silence the Neo4j notification warnings on the retrieval driver session (minimum severity OFF), with a test that the lookup still returns.
2. **Stemming.** Rebuild `section_text` with the `english` analyzer. `apply_schema` must drop and recreate the index when its analyzer differs, because `IF NOT EXISTS` won't change it. This rebuilds a search index and deletes no data. `lucene_query` stays an OR of escaped terms. Red test first: a fixture section headed "Resistance" is found by "resistant".
3. **"Not in your books" cutoff, and fair scoring for it.**
   - When a question anchors on no name, and both the top meaning score (cosine) and the top word score fall below cutoffs, `Retrieval` returns no passages and a miss reason saying the books don't cover it. Fused rank scores can't be thresholded, so the cutoff reads the raw scores before fusion.
   - The cutoffs are named constants in `backend/canon/retrieval.py`, calibrated on the main set and the practice set.
   - Eval scoring: a question with empty gold counts as a hit when nothing comes back, and as a miss otherwise. State this scoring change in the PR. Save new baselines from the same run.
   - Hard rule: no answerable question in either set may lose its hit to the cutoff. If no cutoff separates the two groups, ship no cutoff, and report the measured overlap in the PR.
4. **Phrase table.** `backend/system/dnd5e.py` gains `RULE_PHRASES`, mapping a rule term to how players say it. For example, dehydration gets "run out of water" and "no water"; stable gets "stop rolling death saves" and "stabilize"; Influence gets "talk into", "persuade" and "convince". Write it from the glossary headings, keep it small (at most about 40 entries), and keep each phrase general, never a copy of an eval question. `load_srd` writes the table onto the graph at load time, the same way edition reaches canon, so canon never imports `system`. When a question contains a phrase, retrieval adds the rule term to the word search terms and to the meaning query. That feeds the guess path only. It never creates an anchor, because an alias match is a fact and this is a guess.

r18 (cover) is in scope only if steps 2 to 4 fix it as a side effect. A ranking change aimed only at it is out.

Rejected: rewording queries with a model on every lookup (adds a model call per lookup; milestone 2's DM already writes its own query, so measuring that belongs to M2 with a cost card). A reranker, and bigger or paid embeddings (parked: slower, or data sent out). Phrase matches as name anchors (would treat a guess as a fact).

## Done when

- CI blended first hit is at least 90% on the main 44 questions, and names-and-words doesn't drop. New baselines are saved.
- The practice set doesn't drop from its before-run, and at least 9 of the 17 pass. The before and after numbers are in the PR.
- r43, r44 and the 5 practice no-answer questions come back empty, and no answerable question loses its hit.
- The blended median lookup is still at or under 0.3 s, and the slowest at or under 1 s in CI. The timing is printed in the PR.
- Every new behavior has a test that failed first. The red runs are pasted in the PR.

## Wrong if

- The main score rises but the practice set doesn't, which would mean the fixes are tuned to the main 44.
- The cutoff empties out any answerable question.
- A lookup gets slower than the budget, or a phrase match shows up as a name anchor.

## How it's built

- One PR on a fresh branch from main, one Sonnet builder, test-first. Review: doubt-driven-development with the skeptic agent (rules lookup). Proof: rules-eval-check, with `eval_retrieval --compare` before and after each step pasted in the PR, for both the main set and the practice set.
- The cloud sandbox can't fetch the SRD PDF or the embedding model, so the eval runs in CI. A CI step for the practice set is added beside the main eval.
- 13th Age (M2 PR 3) inherits stemming, the cutoff and timing. It adds its own `RULE_PHRASES` in its system module (recoveries, escalation die, icons) and calibrates the cutoff on its own eval.

## Out of scope

The 13th Age reader itself (M2 PR 3). Query rewriting by a model. Rerankers and other embedding models. Section chunking (it matters for the long 13th Age chapters, so it's flagged to M2 PR 3, not done here). The `entity_search` index.

## Needs Seth's go

None beyond Build now. The index rebuild drops and recreates a search index on whatever database `apply_schema` points at. That deletes no campaign or canon data, but it runs against the development database the next time Seth applies the schema.

## Design map

Rows of `docs/design-map.md` this touches: N1 rules lookup (its eval column gains `evals/rules-practice.yaml`) and N8 game system. Areas: `canon` (retrieval), `graph` (schema), `system` (dnd5e phrase table), and scripts (`load_srd`, `eval_retrieval`, `apply_schema`).

- No new link. The phrase table travels from `system` to `canon` as graph data written at load time, like edition. `canon` never imports `system`. `scripts -> system` and `scripts -> canon` already exist.
- No new two-way link.

## Files

- `backend/canon/retrieval.py`
- `backend/canon/questions.py` (phrase expansion beside `content_terms`, if it fits there)
- `backend/graph/schema.py`
- `backend/scripts/apply_schema.py`
- `backend/system/dnd5e.py`
- `backend/scripts/load_srd.py`
- `backend/scripts/eval_retrieval.py`
- `.github/workflows/ci.yml` (practice set step, timing budget)
- `evals/rules-practice.yaml` (this PR), `evals/baselines/` (new baselines)
- `docs/design-map.md` (N1 eval column)
- Tests: `tests/test_canon/test_fused_retrieval.py`, `tests/test_canon/test_eval_rules_scoring.py`, `tests/test_system/test_dnd5e.py`, and a new `tests/test_canon/test_rule_phrases.py`

## Outcome (2026-12-08)

Built, measured, then slimmed on Seth's card "Slim it to timing and scoring". With all four steps, main blended first hit went from 84.1% to 88.6%, but the practice set stayed at 4 of 17. The phrase table fixed only the questions it was written for (r35, r37, r41). Stemming gained nothing and moved p02 from rank 2 to rank 5. No raw-score cutoff separated the no-answer questions: p16 scores above every answerable question. This PR keeps per-lookup timing with CI budgets, the quiet retrieval session, the no-gold scoring fix, and the practice set as a second CI gate. Stemming, the phrase table and the cutoff are reverted. Look back: the outside proof held, and the practice set caught a gain that didn't generalize. The next lever is the DM putting questions into rulebook terms (milestone 2, measured with a cost card first).
