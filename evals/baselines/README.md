# Saved answer-eval runs

A baseline is what `eval_answers --save` writes: pass counts per question and
the sample size, and nothing else. No prose from any book, which is why these
are committed while everything under `data/` is not.

## Why they exist

`eval_answers` runs a model, so its number moves between runs of identical
code. Without a recorded run there is nothing to compare against except
somebody's memory of a number, and a remembered figure cannot carry an
interval. That is not hypothetical: a run measured 64%, was compared against a
remembered 73%, and the honest verdict had to be "this cannot be resolved
either way" -- when the two runs were 4 points apart and the harness could only
resolve 11.

## Using one

    uv run python -m backend.scripts.eval_answers --repeat 12 \
        --save evals/baselines/YYYY-MM-DD-what-changed.json --label "..."

    uv run python -m backend.scripts.eval_answers --compare before.json after.json

`--compare` spends nothing. It reports whether zero sits inside the interval,
and says plainly that a run showing no change does not show the absence of one:
a real effect smaller than the resolvable difference looks exactly the same.

## What these measure

Both books, since `2026-08-25-both-books`. A question declares its `book`;
absent means `cos`. The declaration is explicit rather than derived because an
answer question carries no gold section id to read a prefix off -- unlike the
retrieval set, where the book IS derivable and therefore is.

**Never a campaign.** These construct retrievers with no campaign, so a DM's
own material cannot reach a measurement of what the BOOK supports. That is
pinned by a test asserting the word does not appear in either harness.

## A run is only comparable to one taken over the same questions

Adding questions invalidates a baseline rather than extending it. The 108
sample run below measured ten Barovia questions; the 228 sample run measures
twenty across two books. They are not two points on one line, and `--compare`
will happily subtract them anyway -- it compares numbers, not suites.

## The runs

| File | Samples | Rate | 95% CI | Scope and what had changed |
|---|---|---|---|---|
| `2026-08-25-post-homebrew.json` | 108 | 68% | 58–76% | **Curse of Strahd only.** The campaign chain, homebrew, and the chapter-anchor ranking rule. First recorded baseline; its interval contains the 73% the project had been carrying unrecorded, so nothing suggested a regression. Superseded as a comparison point by the row below. |
| `2026-08-25-both-books.json` | 228 | 73% | 67–79% | **Both books**, ten questions each. Per book: cos 70% (61–78%), kftgv 76% (67–83%). Those intervals overlap heavily, so the six-point gap is NOT a real difference. |
| `2026-08-26-edges-as-shipped.json` | 570 | 85% | 82–88% | **Control arm** for the edge-filter question above. Per book: cos 80%, kftgv 89%. |
| `2026-08-26-edges-filtered.json` | 570 | 85% | 82–88% | **Treatment arm**, `--only-supported-edges`. Identical to the control within ±4%. |
| `2026-08-26-citation-rule.json` | 228 | 83% | 78–88% | Same twenty questions; the citation rule was given a reason. **+10% against the row above, 95% CI +3% to +18% — the first change this project has measured as real rather than asserted.** Per book: cos 81% (72–87%), kftgv 86% (78–91%). Compare future runs against this one. |

## What the citation change did, and what it did not

Every answer failure was one shape: correct and uncited. The instruction
existed in both the system prompt and the canon preamble, and was the ONLY rule
in either with no reason attached -- every neighbouring bullet explains its
consequence at length. Giving it one moved a06 from 0/12 to 11/12 and b03 from
2/12 to 12/12.

A SECOND EDIT IS RECORDED AS NOT MEASURABLY BETTER. The first wording said
"every answer drawn from a passage carries a citation", which a model can
satisfy by deciding its answer is not drawn from one: a10 hedges "the canon
does not provide specific details", states a canon fact anyway, and cites
nothing. The second closed that by requiring a citation for any fact taken from
the block even inside an answer that says canon is thin. Against the first:
+1%, 95% CI -6% to +8%. **Zero is inside that interval.** The second wording
shipped because it reasons correctly about a case that is understood, not
because the numbers preferred it -- and this is written down so nobody later
reads the change as evidence it worked.

a10 STILL SCORES BELOW ITS BASELINE, 7/12 to 4/12, inside a run that gained 10
points overall. Its own note explains why it is unusual: the section that
answers it is a known anchored miss for retrieval, so the model is hedging
honestly about canon it genuinely did not receive, and the suite counts the
hedge as uncited. That is arguably right behaviour scored as wrong, and it is
left alone rather than tuned away.

## The edge filter: asked three times, now answered

`--only-supported-edges` withholds a guessed edge whose cited sentence a model
judged unsupported or reversed. It would remove **234 of Curse of Strahd's 598
proposed edges and 757 of Golden Vault's 1,541** -- half the anthology's
guesswork -- so if bad edges were costing answers, this is where it would show.

It was measured twice before and both runs were too weak to say anything:
+1% (CI -8 to +9) over ten Barovia questions, then +4% (CI -2 to +11) over 228
samples. The second was tempting -- a10 moved 1/12 to 10/12 -- and tempting is
exactly when to buy more samples rather than believe it.

At 570 samples per arm, same questions, same code, one flag apart:

    edges as shipped     483/570 = 85%
    only supported       482/570 = 85%
    change               -0%   95% CI -4% to +4%

**It buys nothing.** The interval is now tight enough for that to mean
something, and the earlier +4% was noise. Both arms are recorded below so the
next person to wonder can read the answer instead of spending the calls.

What it does NOT say: that the bad edges are harmless in general. It says the
answer suite cannot see their effect at ±4%, on twenty questions whose answers
mostly live in prose rather than in relationships. A question set built to
exercise edges might well find something; this one does not.

## What the current run says, and does not

Golden Vault scores higher than Curse of Strahd here and LOWER on retrieval
(79% against 85%). The answer gap is inside the noise and should not be
believed; the retrieval gap is deterministic and should. A plausible reading of
why answers hold up is that heist prose states checkable facts -- a DC, a name,
a rule -- so a retrieved section is easy to answer from. That is a story, not a
measurement, and it is written here as one.

Every current failure is the same shape: **the answer is right and uncited.**
b03 quotes the Golden Vault's motto verbatim and fails on citation alone. The
one exception, b06, traces to a retrieval miss the other suite already
records (k11, same section), which is the two instruments agreeing.

## rules-first-hit.json (the rules eval, `evals/rules-questions.yaml`)

The CI `rules eval` job loads the SRD 5.2.1 into the test graph, scores the 44
questions, and fails if first-hit, top-3 or any question's first-hit falls
below this file. Ids and outcomes only, no book text. A rise: re-save it in the
same PR (`eval_retrieval --questions evals/rules-questions.yaml --save
evals/baselines/rules-first-hit.json`). The job runs it with embeddings off
(names and words). The blended score, with embeddings on, has its own file,
`rules-first-hit-blended.json`, saved the same way with `--embeddings on`. First scores (2026-12-08, before PR D's fixes): names and words 0% first hit, 73% top 3; blended 2% first hit, 73% top 3.

## 13th-age-words-only.json (the 13th Age 2e rules eval, `evals/rules-questions-13th-age.yaml`)

Both books (Heroes' Handbook, Gamemaster's Guide) searched as one system: `eval_retrieval
--system 13th-age-2e --embeddings off --save evals/baselines/13th-age-words-only.json`.
Ids and outcomes only. The books are private and never reach CI, so
`tests/test_canon/test_13th_age_real.py` checks this file only where the PDFs sit under
`data/books/13th-age-2e/`. First scored run (2026-12-08, cloud, names and words because the
embedding model cannot be fetched there): 42.5% first hit, 50% top 3, every gold id resolved.
The blended run with embeddings has its own file, `13th-age-blended.json`.

## 13th-age-blended.json (the same 13th Age 2e eval, embeddings on)

Same 40 questions and both books: `eval_retrieval --system 13th-age-2e --embeddings on
--save evals/baselines/13th-age-blended.json`, with the local embedding model
(`local_embedding_model` in backend/core/config.py), so no paid model runs. Ids and outcomes
only. First run (2026-12-09, local, after a fresh `load_13th_age --apply` into the test graph):
40% first hit, 67.5% top 3, recall 78%, MRR 0.53, lookup median 0.26s and slowest 0.39s. The
words-only run on the same load reproduced 42.5% first hit and 50% top 3. Embeddings lift top 3
by 17.5 points but trade first hits: t20, t25 and t26 gain one, t14, t16, t23 and t29 lose
one. Both stay well short of the 85% first-hit bar. 21 of 40 questions still anchor on no name.

Re-saved 2026-12-09 with the gated local reranker (`docs/plans/13th-age-reader-rerank.md`: a
cross-encoder re-sorts the top 5 passages when no resolved name leads): 60% first hit, 67.5% top 3,
MRR 0.65. Eight questions gain a first hit (t07, t08, t09, t10, t11, t15, t23, t29), none lose one.
Lookup median 0.32s and slowest 0.74s on Seth's Mac; the 13th Age run's limit is 0.45s median, 1.0s
slowest (Seth, 2026-12-09).

## rules-practice-first-hit.json, re-saved with the reranker

The held-out SRD practice set, re-saved 2026-12-09 in the reranker PR: first hit 23.5% to 29.4%
(p02 and p09 gain, p01 loses: "falling off a 60-foot cliff" anchors on a name, but a text passage
led, so the reranker ran and placed `falling-hazard` third). Top 3 unchanged at 41%.

## Rules baselines rescored over answerable questions (2026-12-09)

`docs/plans/grade-no-answer-questions.md`: first hit, top 3, MRR and recall now count only the
questions the books can answer; the no-answer questions get their own "came back empty" figure.
Every rules baseline was rescored by arithmetic (each no-answer question was a miss in all of
them, which the rescoring asserted): SRD names and words 71.4% / 81.0% of 42, SRD blended
88.1% / 88.1% of 42, practice 41.7% / 58.3% of 12, 13th Age names and words 47.2% / 55.6% of 36,
13th Age blended (with the reranker) 66.7% / 75.0% of 36. Not in the books: 0 came back empty
in every set.

## rules-dm-path-srd.json and rules-dm-path-practice.json (2026-12-10)

The DM path: the searches Claude wrote for each question (`record_rule_searches`, recorded
passes in `evals/rule-searches/`, ids and Claude's own words only), scored through the lookup's
own merge with `eval_retrieval --searches`. CI scores the SRD and practice A files against these
and fails on a drop. Shipped wording is pass A: one full-question search. Four passes on
Seth's plan: raw wording, A (one search), B and C (up to three keyword searches), D (a full
sentence plus up to two more). First hit, over answerable questions, blended retriever:

| set | raw | A (shipped) | B | C | D |
| --- | --- | --- | --- | --- | --- |
| SRD main (42) | 88.1% | 90.5% | 92.9% | 90.5% | 88.1% |
| SRD practice (12) | 41.7% | 83.3% | 100% | 91.7% | 83.3% |
| 13th Age (36, local only) | 66.7% | 77.8% | 52.8% | 52.8% | 72.2% |

Extra searches never beat one good search on 13th Age and made lookups slower (median 0.35s
for A, 0.90s for B, 0.65s for D; the local budget is 0.45s). The 13th Age DM-path scores are
not in CI (the books are private) and are in the PR body.

How to read the DM-path figures: each search goes through one retriever (the book holding the
gold section), not through every book of the system as play does, so cross-book interleaving is
not exercised. With several searches the path, terms and miss reason in the saved rows come from
the first search only. Shipped A files have one search per question, so neither applies to them.
