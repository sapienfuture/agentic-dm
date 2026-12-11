---
name: dm-orchestrate
description: "agentic-dm only, when Seth has several Codex tasks building at once: hot-file check, stacked starts, hand-back checks, follow-up sorting, ready PRs to the merge desk."
---

# `dm-orchestrate`: running parallel builders

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

Coordinator routine. **Codex notes:** only applies if Seth has you run several Codex tasks at once. The parts that carry over:
- Before parallel pieces: read each plan's `## Files` and `docs/hot-files.md`. Two pieces never edit one hot file at once: hold or stack the later one.
- Stacked starts on a green unmerged parent; never rebase or force-push.
- Check every hand-back against GitHub (PR number, head commit, files, CI on that head) before calling it done; use `.claude/agents/handback-checker.md`.
- Sort follow-ups the same day. Offer what can now run in parallel.
- Ready + green PRs go to the merge desk as they are; never merge, auto-merge or label.
