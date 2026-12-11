---
name: rules-eval-check
description: "Proves a retrieval, rules-lookup or DM-agent change didn't make answers worse. Use before marking a PR ready when it touches backend/canon/, retrieval, rules or backend/agents/. Runs eval_retrieval before and after, compares against evals/baselines/, and pastes the delta into the PR."
---

Read and follow `.claude/skills/rules-eval-check/SKILL.md`. Where it names Claude-only machinery (decision cards, threads, subagents, hooks, the merge desk), use the Codex equivalents in `.agents/codex.md` section 1.
