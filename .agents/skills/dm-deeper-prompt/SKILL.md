---
name: dm-deeper-prompt
description: "agentic-dm only: on any ask from Seth bigger than a one-line fix, rewrite it into a deeper version of the same task before working. 'As typed' skips it."
---

# `dm-deeper-prompt`: rewrite an ask into a deeper version of the same task

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

**When:** automatically on any ask bigger than a one-line fix (not merges, yes/no answers, status questions, or follow-ups inside a task). "As typed" skips it.
**The point is depth, not size.** Go to the evidence first; the rewrite is usually narrower. Anything that adds a feature, a screen or a second problem goes under "Not included" (and becomes a "Later" issue). If the evidence points one level up (a shared helper, the graph model, the system module), widen to that cause, mark it **Wider: root cause** with one line of evidence, and send it to `dm-office-hours`.
1. **Read just enough, in the code** (minutes): the plan in `docs/plans/`, the code it names, `evals/`. README.md and PLAN.md have claimed features the code lacks; check every fact in code. Inventory the raw evidence and tools before reading the examples below.
2. **Answer four questions, specific to this fork:**
   1. *What a top professional would add* (name the profession: veteran GM, search engineer, game designer, security reviewer; one to three things and why).
   2. *The rawest material* (section text in the test Neo4j, eval question files and baselines, a CI log's timings, the 13th Age PDFs, Seth's own words) vs the digested version the ask leans on.
   3. *Methods and tools* (a failing pytest on real Neo4j first, `eval_retrieval --compare`, an import graph, a timing run); best tool first and whether the repo has it.
   4. *Proof that isn't the agent or Seth* (a red-then-green test, an eval delta against `evals/baselines/`, lookup speed against its CI budget, CI green on the head). Say what you'd see if right and what shows it's wrong.
3. **Mark anything that needs Seth's go** (AGENTS.md › Protected actions) and offer a version without it.
4. **Rewrite** (about 150 words, up to 250): same goal in one sentence; Start from; Method; Done when; Wrong if; Out of scope; Needs Seth's go (or "none").
5. **Automatic mode output:** one ~120-word block at the top of your reply (expert, what they'd raise, raw material vs what the ask leaned on, outside proof, code facts found, the rewrite in a quote). Research asks proceed on the rewrite in the same turn; build asks go to `dm-office-hours` unless Seth said "just do it".
   **Full form** (when Seth asks for it): the four answers, the rewrite, Not included, then ask: 1 run the deeper version; 2 take it to office hours first (right for a build with no plan); 3 keep the original.
6. **Look back:** when the work finishes, add one line to its plan or PR: did the outside proof hold, did the rewrite change what was done.
