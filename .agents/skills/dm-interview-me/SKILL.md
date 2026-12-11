---
name: dm-interview-me
description: "agentic-dm only: settle one of Seth's decisions (AI provider, mic setup, which books, what to freeze, rulings UX) one question at a time with a guess, then write the locked decisions down."
---

# `dm-interview-me`: settle one of Seth's decisions

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

For decisions only Seth can make (AI provider, mic setup, which books, local vs cloud, what to freeze, how a ruling shows on the DM screen).
1. Read the code, README (verify in code), PLAN, earlier plans. Look up anything that changes over time (model names, prices, speech services) on the web. Write `HYPOTHESIS: ...` and `CONFIDENCE: ~40% (missing: ...)`.
2. Ask questions, each with 2 to 4 options and your pick; bundle independent ones in one round. Ask about what happens at the table, not code. If an answer sounds like convention, ask what he'd want if he didn't have to justify it.
3. Restate ("Decision 1..., Out of scope...") and get an explicit "Lock these" ("sounds good" isn't a yes).
4. Stop when you can predict his next three answers. Write "Locked decisions (Seth, <date>)" as a markdown doc; committing it to `docs/<topic>.md` needs his OK and goes through a branch and draft PR. Don't start building in the same turn.
