# Milestone 1 plan: rules lookup from the 2024 Basic Rules

Date: 2026-12-08. Living version: https://claude.ai/artifact/4jkzEWeUfQiTZBfA31CsxP

Goal: ask a rules question ("what does Grappled do?", "can I take two reactions?") and get the exact words from the 2024 Basic Rules, with the book, section, page and edition, right first time for at least 9 of 10 questions. No AI writes or rewrites the answer, and nothing paid runs: a free embedding model on Seth's own machine (and in CI) helps find passages.

Deeper prompt: ran

## Locked decisions (Seth, 2026-12-08)

- Scope: the 2024 Basic Rules only (the free D&D Beyond book, the same text as SRD 5.2). Spells and options found only in the Player's Handbook come back as not found. The PHB and 2014 books come later.
- Source: read the openly licensed SRD 5.2.1 PDF (CC-BY-4.0), not the D&D Beyond reader. The D&D Beyond path waits for the owned-books step. The PDF stays out of git, under gitignored `data/`.
- Finding: by name (a spell, condition, action, item) and by words, for questions that name no rule.
- Embeddings: built in from the start, as a free local model (never a paid outside service), blended with names and word search. The eval scores the lookup with and without embeddings, so their gain is measured.
- Measure: a rules eval runs in CI on every PR. CI downloads the PDF; it is never committed. A drop blocks the PR.
- Bar: the first passage shown is the right one for at least 90% of the eval questions.
- Folded in: canon retrieval and lookup stop importing campaign code (gap 2 from the design check), so rules lookup stands apart from campaign data.
- Standing rules: game-system specifics live in one place; only D&D 5e exists; each passage records its edition.

## Chosen approach

Reuse what already works for the 2014 SRD and give it a second document. The fork already reads the SRD 5.1 PDF by its heading fonts, with no model, and loads each spell, condition, item and monster as a named entry with its own section. Retrieval already finds entries by name and falls back to a word search over section text. Quotes are already verbatim slices.

The work: teach the PDF reader a second document (SRD 5.2, edition 2024), give 5e one home that names its rule sources and editions, add a local embedding search beside the word search (merged by reciprocal rank fusion), write a rules eval from the PDF before any tuning, run it in CI, and tune until 90% first-hit.

Rejected:

- D&D Beyond reader for the Basic Rules: needs a third-party server signed in to Seth's account; deferred to the owned-books step.
- Names only: misses plain-language questions, which are most table questions.
- A paid embedding service (DMCopilot uses Voyage): sends every question to an outside company and costs per call; a local model does the same job free. An AI reranker: held back unless the blended lookup can't reach 90%.

## Start from

- `backend/canon/srd.py` (font-ladder reader, one hard-coded document) and `backend/scripts/load_srd.py` (writes `:Book`, `:Section`, `:Entity`, `:Alias`, marks the book public)
- `backend/canon/retrieval.py` (name anchors plus the `section_text` word index) and `backend/canon/passage.py` (verbatim slices)
- `backend/scripts/eval_retrieval.py` (already takes `--questions`, `--save`, `--compare`) and `evals/canon-questions.yaml` as the model for how questions are written
- `tests/test_canon/test_srd.py`, `tests/test_player/test_rulebooks.py`, `tests/test_canon/test_passage.py`
- The SRD 5.2.1 PDF from https://dndbeyond.com/srd (CC-BY-4.0), downloaded into gitignored `data/`. A text extraction Seth uploaded is in the project files for writing eval questions; it is never committed.
- Gap 2: `backend/canon/retrieval.py` imports `campaign.chain.adjacent_homebrew` and `campaign.model.is_campaign_id`; `backend/canon/lookup.py` imports `campaign.model.REJECTED`

## Pieces

Five PRs, built test-first. A runs alongside B; E and C both need B's sections and can run side by side; D only if C's first blended score is under 90%.

| PR | What ships | Needs |
| --- | --- | --- |
| A. Canon stands alone | The homebrew overlay moves from canon retrieval into campaign code (campaign wraps the retriever's result); the rejected-status constant moves to canon's own ids. Canon imports nothing from campaign. | none |
| B. SRD 5.2 reader | One 5e home naming its rule sources (SRD 5.1 = 2014, SRD 5.2 = 2024) and the default edition. The PDF reader takes a per-document spec (heading fonts, entry chapters, edition, licence) measured off each PDF. A fetch script downloads the 5.2 PDF and checks its checksum. The loader writes it as a public rulebook with edition 2024 on the book and every section. | none |
| E. Embedding search | A free local embedding model (name in settings, chosen by looking up current models at build time) embeds each rules section at load time into a Neo4j vector index. Retrieval runs word search and embedding search side by side and merges the two rankings by reciprocal rank fusion, after name lookup. A switch turns embeddings off so the eval can score both ways. | B |
| C. Rules eval in CI | About 40 questions in `evals/rules-questions.yaml` (spells, conditions, actions, equipment, glossary terms, and plain-language questions that name no rule), written from the PDF before retrieval runs, gold as section ids. A CI job downloads the PDF, loads it into the test database, scores first-hit with and without embeddings, and fails on any drop below the saved baseline. | B (E for the blended score) |
| D. Tune to 90% | Alias, word-search and blending fixes for each miss, each with a test, until blended first-hit reaches 90%. The question file is frozen: no edits to questions or gold after the first run. | C, E |

## Done when

- The design-map import test fails if canon imports campaign again, and the `campaign canon` two-way row is gone from `docs/design-map.md`. All existing tests pass unchanged.
- A test proves every rules passage returned for the eval questions is a verbatim slice of its section text.
- A test proves every SRD 5.2 book and section records edition 2024, is marked public, and records its licence.
- The CI rules-eval job is green on main with blended first-hit at or above 0.90, reporting the names-and-words score beside it, and its baseline is saved under `evals/baselines/`.
- The adventure eval (`evals/canon-questions.yaml`) shows no change when run on Seth's Mac with his books.
- No PDF or book text in git: a guard fails the PR if a `.pdf` file is committed.

## Wrong if

- First-hit stalls below 90% even blended, which would mean this lookup can't carry rules questions without a reranker.
- Questions or gold change after the first scored run (the score would be measuring itself).
- A returned quote differs from the PDF's words.
- The CI download breaks often enough that the rules job becomes a flaky gate.
- Embeddings add nothing over names and word search on the eval; then they come out rather than stay as moving parts.

## Steps that need Seth's go

- Each merge, on Seth's word for that PR at its current head, with CI green.
- Nothing here is paid: no paid model runs in the lookup, loader or eval.
- CI downloads the SRD PDF from dndbeyond.com and the embedding model's files from its public host (cached). Neither receives Seth's data; they are new outside dependencies. The new package goes in through its PR.

## Design map

Rows of `docs/design-map.md` this touches: N1 rules lookup (its eval column becomes `evals/rules-questions.yaml`), N4 book to canon, N8 game system (its area stops being empty), and the `canon`, `campaign` and `system` areas.

- Removed coupling (PR A). The `canon -> campaign` link and the `campaign canon` two-way row are deleted in the same PR, so the design-map test blocks the import's return. The links line becomes `canon -> core`.
- New link (PR B): `system -> canon, core`, one-way. The 5e module in `backend/system/` names its rule documents using the PDF reader's spec type from canon. Canon never imports `system`: the edition is written onto the graph at load time, and retrieval reads it from there. PR B adds the line to the map. Embedding search (PR E) lives inside canon and takes its model name from core settings, so it adds no area link.
- No new two-way link.

## Files

- `backend/canon/retrieval.py`
- `backend/canon/lookup.py`
- `backend/canon/ids.py`
- `backend/campaign/chain.py`
- `backend/campaign/model.py`
- `backend/agents/canon_context.py` (if it needs the campaign-wrapped retriever)
- `backend/canon/srd.py`
- `backend/canon/passage.py` (page and edition on a passage, if not already carried)
- `backend/canon/embeddings.py`
- `backend/graph/schema.py` (vector index)
- `backend/core/config.py` (embedding model name)
- `backend/system/__init__.py`
- `backend/system/dnd5e.py`
- `backend/scripts/load_srd.py`
- `backend/scripts/fetch_srd.py`
- `backend/scripts/eval_retrieval.py`
- `evals/rules-questions.yaml`
- `evals/baselines/` (new rules baseline)
- `.github/workflows/ci.yml`
- `docs/design-map.md`
- `pyproject.toml` (embedding package)
- `tests/test_canon/test_srd.py`
- `tests/test_canon/test_retrieval.py`
- `tests/test_campaign/` (homebrew overlay tests follow the code)
- `tests/test_player/test_rulebooks.py`

## Assumptions and open questions

- The SRD 5.2.1 PDF has a text layer with heading fonts that separate cleanly, like 5.1 did. The builder measures them first; if they don't, PR B stops and comes back.
- Eval questions are written in the cloud from the text extraction Seth uploaded; gold ids are mapped once PR B fixes the section id scheme.
- Campaigns naming their game system (a `system` field) is left for milestone 2, since only 5e exists and nothing reads it yet.
- The PDF download link and checksum are pinned in one place; a new SRD version is a deliberate update, not a silent change.
- Edition handling when both editions are loaded (prefer 2024, show 2014 only when asked) waits for the 2014 step.
- Neo4j's vector index works in the Community edition the fork runs; the builder confirms this first. If not, PR E stops and comes back.
- The embedding model is small enough to run on CPU on Seth's Mac and in CI within a few minutes per run.
- Retrieval's own notes say "no embeddings, by design"; PR E rewrites that note, since this plan changes the rule on purpose.

## Reranker (PR F)

A small cross-encoder (`Xenova/ms-marco-MiniLM-L-12-v2`, Apache-2.0, ~120 MB, CPU, through fastembed beside the embedding model) reorders rulebook search results. It never writes text; passages stay verbatim slices.

- Applies only to a `:Book {reference: true}` rulebook. The adventure path is unchanged.
- It scores the top `reranker_pool` (30) word and meaning candidates. In `first` mode the sections the question names stay ahead of the reranked rest; `pooled` reranks them together.
- `reranker_floor` drops candidates under a score, so a question the book does not answer returns nothing. The floor is fit to the 44 frozen questions, and the PR says so.
- `reranker_enabled` off reproduces PR D exactly. The model name, switch, pool, floor and mode all live in `backend/core/config.py`.
- CI scores three ways (names and words, blended, blended plus reranker), each with its own baseline that blocks drops.

### Design map

Area: canon. New module `backend/canon/rerank.py` imports only `core`; `retrieval.py` imports it. No new loop.
