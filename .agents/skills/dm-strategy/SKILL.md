---
name: dm-strategy
description: "agentic-dm only, when Seth asks what to focus on or where the fork stands: run tools/workflow/strategy_numbers.py and give one recommendation."
---

# `dm-strategy`: "what should I focus on?" (on demand only)

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

1. Run `uv run python tools/workflow/strategy_numbers.py --days 7` and quote what it prints (merged PRs per plan area, tooling-only share, ready PRs waiting on Seth with ages, idle drafts). Never recount or round; say if a number is missing.
2. Read `docs/plans/roadmap.md` and the milestone plans for each finish line.
3. Reply under 150 words: **Focus** (the script's numbers), **Waiting on Seth**, **Recommendation** (one thing to do first, one to stop or park, naming the milestone; 13th Age 2e first).
4. Edits nothing, re-orders nothing, takes no protected action. A decision goes to Seth as one question with your pick. "Nothing needs you; keep going on X" is a valid answer.
