---
name: dm-architecture-review
description: "agentic-dm only, and only when Seth asks for an architecture review: read-only axiomatic design audit and deep-module review that seeds or checks docs/design-map.md."
---

# `dm-architecture-review`: only when Seth asks for it by name

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

Read-only axiomatic-design audit and deep-module review that seeds or checks `docs/design-map.md`. No code edits, no paid calls; report goes **outside the repo**; stay out of `.env`, `data/`, harvests, book text, Neo4j data.
1. **Scope:** hot spots (`git log --since=1.month --name-only`), the map and `CONSTRAINTS.md`, or the area Seth names.
2. **Axiomatic audit:** 5 to 12 needs in Seth's words from `docs/plans/roadmap.md` and the code (frozen features get one row); one owning area per need (paths, main files, guard test or "none yet"); game-system specifics in one area; import graph (Python with `grimp` or a scratch script outside the repo; `web/` with a scratch script), counting cross-area links, two-way pairs, loops, catch-all size; design matrix with top couplings, cost, one- or two-way. Bar: no new two-way link without a reason.
3. **Deep-module pass** (fresh reviewer, read-only): friction questions per hot spot; deletion test for pass-throughs; one adapter = hypothetical seam (the model provider is the real seam); near-copies side by side (two retrieval paths, two importers, scripts that each open Neo4j), each missing item a candidate bug.
4. **Check** the top candidates' claims in code yourself; mark strength and what they touch (canon writes, rules quotes, DM agent, public-repo lines).
5. **Report:** one self-contained HTML file in plain English outside the repo (needs table, matrix, before/after diagrams, near-copy comparisons, proposed design map). `git status` must be clean.
6. **Hand-off:** each candidate Seth picks goes to `dm-office-hours`. Anything touching canon writes or rules quotes carries a `rules-eval-check` delta and a skeptic review into its plan.
