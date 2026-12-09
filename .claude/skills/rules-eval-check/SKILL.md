---
name: rules-eval-check
description: Proves a retrieval, rules-lookup or DM-agent change didn't make answers worse. Use before marking a PR ready when it touches backend/canon/, retrieval, rules or backend/agents/. Runs eval_retrieval before and after, compares against evals/baselines/, and pastes the delta into the PR.
---

# Rules eval check

Here the proof that a rules or retrieval change works is the retrieval eval.

## Steps

1. **Baseline.** Pick the latest relevant file in `evals/baselines/` (see `evals/baselines/README.md`), or record one on a clean `origin/main` checkout:
   `uv run python -m backend.scripts.eval_retrieval --save evals/baselines/YYYY-MM-DD-before-<change>.json --label "before <change>"`
2. **New run** on your branch:
   `uv run python -m backend.scripts.eval_retrieval --save evals/baselines/YYYY-MM-DD-<change>.json --label "<change>"`
   For the 13th Age rules set, run it as one system, with the speed limits CI uses on the blended run:
   `uv run python -m backend.scripts.eval_retrieval --system 13th-age-2e --max-median 0.45 --max-slowest 1.0 --save evals/baselines/YYYY-MM-DD-13th-age-<change>.json --label "<change>"`
3. **Compare** (spends nothing, reads no graph):
   `uv run python -m backend.scripts.eval_retrieval --compare <baseline> <new>`
4. **Paste the delta** (the `--compare` output) into the PR body under "How it was verified".
5. **Explain any drop.** Name each question that moved from hit to miss and why. A drop with no stated reason blocks ready. Retrieval is deterministic, so a one-question change is a real change.

## Rules

- Scores are over the answerable questions (those with gold sections), and the report says "of N answerable". Questions the books cannot answer are graded on their own line, "not in the books: X of N came back empty". A drop in that count fails the gate like a score drop. A baseline saved before this (no `answerable` field) was scored the old way and must be re-saved, not compared.
- Speed beside accuracy: report lookup time before and after (median and slowest; CI budget 0.3 s and 1 s once the rules-reader plan lands; until then, CI log timing). A slowdown blocks ready like a score drop.
- Evals that need Seth's books (13th Age, his 5e books) run locally or in builder sessions on his machine, never in CI. A cloud session can't run the SRD eval (no PDF, embedding model or tiktoken file): it cites the CI run's numbers instead.
- Retrieval costs nothing (no model runs). Anything that runs a model over the whole question set (`eval_answers`, a paid eval) first needs its estimate shown to Seth on a card.
- Saved runs hold pass counts and section ids only, never book prose. Check a baseline before committing it.
- Gold is section ids in `evals/canon-questions.yaml`, never book text.
- Needs the ingested books in the local database. If the graph is empty, say the check couldn't run; don't claim it passed.
- Never edit an existing baseline file to make a comparison look better. Add a new one.
