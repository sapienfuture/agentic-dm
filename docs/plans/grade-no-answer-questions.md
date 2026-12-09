# Plan: grade no-answer rules questions separately

Date: 2026-12-09. Thread: "Grade no-answer rules questions separately". Doc: https://claude.ai/artifact/6yZPsPTBXu5tjrn83DhNmV

Deeper prompt: ran (automatic mode).

Goal: the rules-lookup score counts only the questions the books can answer, and the "not in the books" questions get their own line, so the headline shows the real ceiling (100%, not 90%).

**Wider: root cause.** The cap is not a 13th Age problem. One scoring function grades every rules eval, and all three sets carry no-answer questions: the SRD set has 2 of 44, the held-out practice set 5 of 17, the 13th Age set 4 of 40. The fix goes in the shared scorer and covers all three.

## Locked decisions (Seth, 2026-12-09)

- "and 3": grade the not-in-the-books questions separately.
- Card "Build now": all three rules sets, one PR, Sonnet builder.

## What the numbers become

Every saved baseline scored all of its no-answer questions as misses (the lookup always returns something), so the new figures follow by arithmetic, with no re-run:

| Set | First hit now | Answerable only | Top 3 now | Answerable only |
|---|---|---|---|---|
| SRD, names and words | 68.2% | 71.4% | 77.3% | 81.0% |
| SRD, blended | 84.1% | 88.1% | 84.1% | 88.1% |
| SRD practice | 23.5% | 33.3% | 41.2% | 58.3% |
| 13th Age, names and words | 42.5% | 47.2% | 50.0% | 55.6% |
| 13th Age, blended | 40.0% | 44.4% | 67.5% | 75.0% |

The no-answer line reads "came back empty: 0 of n" for every set today. No cutoff separating them has been found (PR 30 shipped it at zero).

## Chosen approach and why

Change the shared scorer in `eval_retrieval.py`, not the question files:

1. A question with gold sections is answerable; one with none is a no-answer question.
2. First hit, top 3, MRR and recall are computed over answerable questions only. The report says "of 36 answerable".
3. A separate figure counts the no-answer questions that came back empty, by id.
4. The CI gate keeps its per-question check, so a no-answer question that used to come back empty and stops still fails it. It also fails if the empty count drops.
5. A saved run records the answerable count and the no-answer figure. `--compare` prints both, and says plainly when an old file was scored the old way.
6. The five rules baselines are rewritten by the arithmetic above, with a note in each label. CI proves the SRD ones: its runs must say "no drop" and show no rise.
7. The 13th Age eval command in the rules-eval-check skill gains the speed limits CI uses on the blended run.

Rejected: a new field marking no-answer questions (the empty gold list already says it); dropping them (loses the only check on confident wrong answers); fixing only the 13th Age set (the practice set is hit hardest).

## Start from

- `backend/scripts/eval_retrieval.py`: score, summarize, render, check_baseline, _save, _compare
- `tests/test_canon/test_eval_rules_scoring.py`, `tests/test_canon/test_eval_retrieval_baselines.py`
- `evals/baselines/`: rules-first-hit, rules-first-hit-blended, rules-practice-first-hit, 13th-age-words-only, 13th-age-blended
- `.claude/skills/rules-eval-check/SKILL.md`

## Done when

- New tests fail first, then pass: first hit is over answerable questions only; the no-answer figure counts empty returns; the gate fails when the empty count drops; compare prints both figures.
- CI green, and its three SRD eval steps print "no drop" with no rise, which proves the baseline rewrite was exact.
- Lookup speed unchanged: the blended median stays inside CI's limit (scoring adds no lookup work).
- On Seth's Mac: the 13th Age blended run reproduces 44.4% first hit of 36 and 75.0% top 3.

## Game system

None. The scorer is shared by every system's eval.

## Wrong if

- Any SRD CI step shows a rise or a drop after the rewrite.
- A no-answer question can return a confident passage without the gate noticing.
- A headline still divides by the full question count.

## Steps that need a go

None beyond the build. No paid run, no book text: baselines stay ids and outcomes only.

## Coordination

"Score the 13th Age rules reader" changes this script's speed limit and re-saves the 13th Age blended baseline; "Plan DM rewriting rules questions" adds a `--searches` option. This build lands first; the others merge main in only on a conflict.

## Design map

No new link. The change stays inside `backend/scripts` (a composition root) and its tests; row N1 rules lookup is unchanged.

## Files

- `backend/scripts/eval_retrieval.py`
- `tests/test_canon/test_eval_rules_scoring.py`
- `tests/test_canon/test_eval_retrieval_baselines.py`
- `evals/baselines/rules-first-hit.json`
- `evals/baselines/rules-first-hit-blended.json`
- `evals/baselines/rules-practice-first-hit.json`
- `evals/baselines/13th-age-words-only.json`
- `evals/baselines/13th-age-blended.json`
- `.claude/skills/rules-eval-check/SKILL.md`
- `docs/plans/grade-no-answer-questions.md`

## Not included

- A confidence cutoff that lets the lookup say "not in your books". PR 30 found no score that separates them; "Plan DM rewriting rules questions" is the likelier route.
