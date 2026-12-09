# Plan: faster CI

2026-12-08. Goal: a PR's checks finish in about 4 to 5 minutes instead of 10 to 14, without any backend-affecting change skipping a test. Deeper prompt: ran. Full plan with discussion: https://claude.ai/artifact/N1UbNpNB8LK1ackAYkNJsk

## Locked decisions (Seth, 2026-12-08)

- Split the backend tests into 4 parallel jobs, each with its own Neo4j.
- Skip the backend tests and the rules eval only on PRs whose every changed file is under `web/`. Docs PRs run the split suite, because tests read docs, skills and AGENTS.md.
- Speed up the rules eval by caching the SRD embeddings.

## Measured (CI run 48177277977)

- Backend job 10m35s, pytest 9m55s. Rules eval 5m30s, `load_srd --apply` 4m12s. Web 53s, guards 23s, security 15s.
- The merge desk (`tools/merge_desk.py`) reads the whole CI workflow's push-run conclusion, not job names.

## Chosen approach

1. A matrix of 4 backend shards, each with its own Neo4j on 7688, split by recorded test durations (pytest-split), each uploading raw coverage and running the invariants on its own graph.
2. One combining job named `backend`: combines coverage, runs diff-cover at 80% on PRs and ruff, checks every collected test ran exactly once, and fails if any shard failed or was cancelled.
3. A `changes` job with a tested script decides the skip, on pull requests only. Push runs (main, `desk/**`) never skip. An empty list, a git error or any non-web path means run everything.
4. Rules eval: measure whether writes or embeddings fill the 4 minutes (30-minute time box). If embeddings, an on-disk vector cache keyed by model id plus a hash of each section's embedding text, kept in the Actions cache. A changed section or model misses the cache.

Rejected: xdist with 4 databases on one runner (CPU contention); a path-filtered workflow trigger (the desk would read no run); skipping docs-only PRs (tests read docs).

## Done when

- Backend shards finish in 4 minutes or less each and the whole CI run in about 5 minutes or less, timings pasted in the PR.
- Every test id runs exactly once across the shards; combined coverage within 0.5 points of the single-job number.
- Tests prove the skip script skips web-only lists and runs everything for any other path, an empty list and a git error.
- A web-only test PR skips backend and rules eval with `backend` green; a docs-only PR runs everything; a `desk/trial-*` push runs every shard.
- Rules eval scores unchanged against all three baselines, speed budget met, job under 2.5 minutes on a warm cache; a test proves a changed section misses the cache.
- The no-weakening gate passes without the approved-by-seth label.

## Game system

None. CI only.

## Wrong if

- A test runs zero times or twice, or coverage drops.
- A non-web change skips a backend test, or a main or desk run skips anything.
- The desk reads a run as red, missing or still running because of this change.

## Steps that need a go

- Merge on Seth's tap at the PR head with CI green. pytest-split goes through the PR. No paid runs, deploys, deletes or secrets.

## Design map

No new link. The embedding cache stays inside `backend/canon/embeddings.py` and `backend/scripts/embed_sections.py`; CI tooling lives in `tools/ci/`.

## Files

- `.github/workflows/ci.yml`
- `tools/ci/changed_scope.py`
- `tools/ci/check_shard_counts.py`
- `tests/test_guards/test_changed_scope.py`
- `.test_durations`
- `pyproject.toml`
- `uv.lock`
- `backend/canon/embeddings.py`
- `backend/scripts/embed_sections.py`

## Assumptions

- Built stacked on PR 62 (merge desk) to avoid a ci.yml clash.
- If branch protection is added later, require `backend`, not shard names.
