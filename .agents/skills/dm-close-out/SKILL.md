---
name: dm-close-out
description: "agentic-dm only: Claude's end-of-day thread check. Codex does not run it; if Seth asks Codex to close out, list your own open PRs and sort follow-ups."
---

# `dm-close-out`: end-of-day thread check

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

Claude's coordinator runs `tools/workflow/close_out_check.py --threads <file> --last <signature>` over a JSON list of threads (`{title, prs, plan, running, open_cards, can_resolve}`) and posts a CLOSE OUT summary only when a day's verdict changes.
**Codex notes:** depends on Claude project threads; **Codex has no equivalent and should not run it.** If Seth asks Codex to "close out", give a plain list of your own open PRs (ready, draft, waiting on what), and sort follow-ups per `.agents/codex.md` section 2. Close-out never deletes anything and never commits its records (they live outside git).
