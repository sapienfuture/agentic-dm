---
name: dm-office-hours
description: "agentic-dm only: push-back planning interview before building anything bigger than a one-line fix, research and roadmap asks included. Writes a plan, no code."
---

# `dm-office-hours`: push-back planning before any build

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

**Hard gate:** writes no code, runs no builds, starts no paid runs. Output is a plan Seth approved.
1. **Read before asking:** the request, the code it touches, README/PLAN (verify claims in code), `docs/`, `evals/`, earlier plans. Write two lines: what you think Seth wants; confidence % and what's missing. Run `dm-deeper-prompt` first unless "as typed".
2. **Forcing questions, bundled** (independent ones together; skip any the repo answers): Who is this for and what happens at the table today without it? Smallest version that matters at the next session? How will we know it worked (an eval score, word error rate, seconds of lag, the right player named)? What breaks if it goes wrong (a wrong ruling quoted with confidence, book text leaked, an API bill, a lost campaign graph)? Why now?
3. **Challenge the premise:** list three or four assumptions for Seth to mark agree/disagree.
4. **Force alternatives:** two or three genuinely different approaches, one the smallest/cheapest, each with cost (time, API money, risk to data or the public repo), what it gives up, your pick. Wait for his choice; "whatever you think" is not a choice.
5. **Stop** when you can predict his next three answers. Brisk: ask the two that matter and note assumptions.
6. **Write the plan** with every section (write what's owed rather than dropping one): date and one-line goal, `Deeper prompt: ran|skipped`; Locked decisions (Seth, <date>); chosen approach and why, rejected ones in a line each; Start from; Done when (outside checks; a rules-lookup change names a speed number beside accuracy; say which proof CI gives and which needs Seth's machine); Game system; Time box (experiments only); Wrong if; Steps that need a go; **`## Design map`** (rows of `docs/design-map.md` touched; any new link from→to, one- or two-way, and why; how removed coupling is guarded; "No new link" is valid but must be written); **`## Files`** (one backticked path per bullet); Assumptions and open questions. Then ask: "Build now" or "Keep as plan".
7. **Approval** lets you commit only that plan file to `docs/plans/<topic>.md` through a branch and draft PR.
8. **After "Build now"** (Seth's own words only): check `## Files` against open PRs and hold overlaps (see `docs/hot-files.md`); default to one PR; write a builder brief (plan link, locked decisions quoted, Start from and Done when verbatim, the go-list, test-first on 7688, never weaken a test, never label or merge, PR body contents) and either build it yourself in a new task or hand it to Seth.
