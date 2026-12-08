---
name: doubt-driven-development
description: Gets a fresh-context adversarial review of a change before it stands. Use before opening or updating a PR that touches rules quoting, the DM agent, backend/player/, access, or protected actions, and for any decision you're unsure of. Runs the skeptic subagent on the diff, then reconciles its findings.
---

# Doubt-driven development (agentic-dm)

Adapted from [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) `skills/doubt-driven-development` at commit `301b02b` (MIT, © 2025 Addy Osmani; see `../LICENSE-agent-skills.txt`). Rewritten for agentic-dm.

A reviewer that hasn't seen your reasoning catches what you argued yourself past.

## When

Always for changes to: rules quoting (`backend/canon/passage.py`, `backend/canon/lookup.py`), the DM agent (`backend/agents/dm_agent.py`, `backend/agents/tools.py`), player visibility (`backend/player/`), access and sign-in code, and protected actions. For anything else, when you're unsure.

## The cycle (at most three rounds)

1. **Claim.** Write in two lines what must be true, and why it matters if it isn't.
2. **Extract.** Hand over the smallest reviewable unit: `git diff origin/main...HEAD`. Over ~400 lines, split it and review the riskiest part.
3. **Doubt.** Run the `skeptic` subagent with the ARTIFACT (the diff or branch) and the CONTRACT (the issue's "Done when" and "Verify by"). **Don't give it your claim or reasoning.**
4. **Reconcile.** Sort each finding: *contract misread* (fix the contract, re-run), *real* (fix, add a test, go round again), *trade-off* (say so in the PR), *noise* (note it).
5. **Stop** when a round finds only trivia, after three rounds, or when Seth says ship it. Three rounds with real findings means the change isn't ready: say so in the PR.

## In the PR

Under "How it was verified", paste the skeptic's verdict and, per finding, what you did.

## Telling Seth

The skeptic's raw output is for you. Findings that need his call go on a decision card, in plain English with no code: what could go wrong, what's at stake, your recommendation, the options. Fixed findings get one plain line each. Leave out noise.

## Budget

The skeptic reviews one diff, not the repo. Don't run several reviewers at once.
