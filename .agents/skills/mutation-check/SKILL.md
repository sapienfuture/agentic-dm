---
name: mutation-check
description: "Proves a guard is actually tested. Use before marking a PR ready whenever you added or changed a guard (a permission or visibility check, a sign-in branch, a fail-closed path, \"waits for an OK\", a status check that raises). Changes each guard in a scratch copy, runs its tests, and reports killed or survived. A survivor means add a test."
---

Read and follow `.claude/skills/mutation-check/SKILL.md`. Where it names Claude-only machinery (decision cards, threads, subagents, hooks, the merge desk), use the Codex equivalents in `.agents/codex.md` section 1.
