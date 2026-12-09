# Plan: a gated local reranker for the 13th Age rules reader

Date: 2026-12-09. Thread: "Score the 13th Age rules reader". Planned on Seth's card "Plan a proper fix" (07:07 UTC). Building waits for his Build now.

Deeper prompt: ran (automatic mode).

Goal: raise the 13th Age 2e rules lookup's first hit from 40% toward 60% without paid calls. Hold the SRD first hit, and keep lookups inside a speed budget Seth sets.

**The ceiling, up front:** this plan does not reach 85%. The best free result measured is 60% first hit. Four of the 40 questions (t37–t40) have no answer in the books and always score as misses, so even a perfect lookup tops out at 90%.

## Locked decisions (Seth, 2026-12-09)

- Run the score on his Mac; it lands as `evals/baselines/13th-age-blended.json` (card, merged in PR 119).
- Time-boxed free tuning, then the honest score with options (card, 06:12 UTC).
- Plan a proper fix: make power names findable, and run the reranker only when results disagree (card, 07:07 UTC). This reopens the reranker that `rules-reader-free-fixes.md` parked.
- **Open: the speed budget** (see Assumptions). Every reranker setting measured is over today's 0.3 s median.

## What the evidence shows

Everything below was measured on Seth's Mac on a fresh `load_13th_age --apply` into the test graph, with 40 questions, both books and the local bge-small embeddings.

| Run | First hit | Top 3 | Median | Slowest |
|---|---|---|---|---|
| Blended baseline (main) | 40% | 67.5% | 0.26–0.28 s | 0.39–0.47 s |
| Fusion weights or depth changed (5 variants) | 40% | 62.5–67.5% | ~0.26 s | ≤0.71 s |
| Heading words in the question lead | 42.5% | 67.5% | 0.26 s | 0.33 s |
| Clean name variants written as aliases ("(Kin Power)", "?" and comma lists dropped) | 40% | 67.5% | 0.29 s | 0.36 s |
| Reranker on every lookup, top 8, 1500 chars | 50% | 70% | 0.62 s | 0.84 s |
| **Reranker when the top result isn't a resolved name, top 5, 600 chars** | **60%** | **67.5%** | **0.40 s** | **0.67 s** |
| Reranker on every lookup, top 5, 600 chars | 57.5% | 70% | 0.41 s | 0.44 s |

Reranker model: `Xenova/ms-marco-MiniLM-L-6-v2` through fastembed (80 MB, CPU, local). The reranker rows ran on the clean graph, without the alias change.

What this means:
- **Names are not the lever.** Clean name variants anchor "That's Your Best Shot" (t29 gains its first hit), but "Magic Missile" loses one (t24), so the net is zero. Only two questions name a power. The 21 unanchored questions are plain-English questions, not names spelled differently. (My earlier note in the thread said most misses start with names. That was wrong.)
- **The reranker is the lever, and it costs time.** It re-sorts the few passages already found, so it can lift first hit only up to the share already in the top 5 (about 70%).
- **The numbers are noisy.** On 40 questions, one setting change moves the score by up to 15 points: top 5 at 300 characters scores 42.5%, top 5 at 600 scores 57.5%. The build must fix its settings by a rule, not tune them on this eval.

## Chosen approach (one PR)

1. **Settings, not code constants.** Add `rerank_enabled`, `rerank_model`, `rerank_depth` (5) and `rerank_chars` (600) to `backend/core/config.py`. `rerank_top_k` exists today but nothing reads it: reuse or remove it in the same PR.
2. **A local reranker beside the embedder.** It goes in `backend/canon/embeddings.py`, or a sibling `backend/canon/rerank.py`, and loads on first use like `LocalEmbedder`. Its model files are cached under `data/models`, which CI already caches.
3. **The gate.** In `CanonRetriever._retrieve`, after passages are chosen: when the top passage came from a resolved name (`path == graph` with anchors), keep the order. Otherwise re-sort the top `rerank_depth` passages by the cross-encoder score of heading plus the first `rerank_chars` characters. Passages past the depth keep their order. Quotes stay verbatim slices; only the order changes.
4. **Settings fixed before scoring:** depth 5, 600 characters, gate as above. This is the setting from the table, and no further tuning happens on the 13th Age set.
5. **Save new baselines.** Re-save `evals/baselines/13th-age-blended.json`, plus the SRD `rules-first-hit-blended.json` (and the words-only file if it moves), in the same PR.

Rejected:
- Name-variant aliases: net zero on this eval (parked; it would also belong in `backend/system/thirteenth_age.py`, not the shared loader).
- Heading match: +1 question, too small to trust.
- Fusion weights: no change.
- A bigger reranker (bge-reranker-base, 1 GB): slower still.
- Query rewriting by a model per lookup: a paid call each time, and milestone 2's DM already writes its own query.

## Start from

- `backend/canon/retrieval.py` (`_retrieve`, `_fused`, `_from_anchors`) and `backend/canon/embeddings.py`
- `backend/core/config.py` (embedding and RAG settings)
- `evals/rules-questions-13th-age.yaml`, `evals/rules-questions.yaml` (SRD, 44 questions)
- `evals/baselines/13th-age-blended.json`, `evals/baselines/rules-first-hit-blended.json`, `evals/baselines/rules-first-hit.json`
- `.github/workflows/ci.yml` rules eval job (`--max-median 0.3 --max-slowest 1.0`, `data/models` cache)
- The old branch `origin/claude/m1-reranker` (never merged) for how CI fetched a reranker last time

## Done when

- A pytest against the real test Neo4j, written first, fails before the change and passes after:
  - a question whose top passage is not a resolved name gets re-sorted;
  - a resolved-name lead keeps its order;
  - quotes stay verbatim.
- **SRD (CI, the held-out proof):** the rules eval job is green. SRD blended first hit holds or rises against `rules-first-hit-blended.json`, and words-only against `rules-first-hit.json`. Median and slowest stay inside the budget Seth sets.
- **13th Age (Seth's Mac only, never CI):** `eval_retrieval --system 13th-age-2e --embeddings on --compare` against `13th-age-blended.json` shows first hit at or above 55%, with median and slowest inside the same budget. The before and after output goes in the PR body.
- CI fetches the reranker model reliably. It is cached under `data/models` with the embedding model, and a failed fetch fails loudly rather than silently dropping the reranker in CI.

## Game system

Serves 13th Age 2e first; D&D 5e (SRD) must hold. The reranker is system-agnostic ranking, so nothing system-specific is added, and no system is named in canon code.

## Wrong if

- SRD first hit drops.
- Lookups break the budget in CI.
- 13th Age first hit lands under 50% on Seth's Mac. That would mean the setting was noise.
- A quote is not a verbatim slice.
- The CI model download flakes.

## Steps that need a go

- **Changing the CI speed budget** (a CONSTRAINTS/CI number) needs Seth's card OK.
- Nothing else: no paid run, no deploy, no data delete, no book text. Evals over the 13th Age PDFs run on Seth's Mac.

## Design map

Rows touched: N1 rules lookup (canon: retrieval, embeddings) and core (config). No new link: canon already imports core. No coupling removed.

## Files

- `backend/canon/retrieval.py`
- `backend/canon/embeddings.py` (or a new `backend/canon/rerank.py`)
- `backend/core/config.py`
- `tests/test_canon/test_rerank.py`
- `.github/workflows/ci.yml` (only if the model cache step or the budget changes)
- `evals/baselines/13th-age-blended.json`
- `evals/baselines/rules-first-hit-blended.json`
- `evals/baselines/README.md`

## Assumptions and open questions

- **Speed budget (Seth's call).** Today the CI median limit is 0.3 s and the slowest is 1.0 s. The chosen setting measured 0.40 s median and 0.67 s slowest on the Mac. My pick is to raise the median limit to 0.45 s: a Claude reply takes several seconds, so 0.1 s more is not felt at the table. The alternative is to keep 0.3 s, in which case the reranker cannot ship.
- CI runner CPU may be slower or faster than the Mac. The budget is checked in CI, so CI decides.
- Next levers toward 85%, outside this plan:
  - splitting long 13th Age sections into smaller chunks (flagged in `rules-reader-free-fixes.md`);
  - milestone 2's DM writing its own search query;
  - grading "not in the books" questions apart from first hit.

Look back (dm-deeper-prompt): the rewrite pointed at names first. Measuring showed names net zero and the reranker as the lever, so the plan changed.

Built 2026-12-09: 13th Age 40% to 60% first hit, SRD unchanged at 84%, practice 23.5% to 29.4%. The outside proof held on the held-out practice set (net +1). CI's SRD median stays far under 0.3 s (about 0.1 s), so the CI limit did not change; Seth's 0.45 s applies to the 13th Age run on his Mac.
