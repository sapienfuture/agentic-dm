---
name: dm-open-items
description: "agentic-dm only, when Seth asks for 'open items' or a sweep: list open PRs, branches, follow-ups and issues, verify against GitHub, and file only the rows he approves."
---

# `dm-open-items`: sweep what's still open (only when Seth asks: "open items", "what's still open", "sweep")

Codex copy of Seth's Claude account skill of the same name. Read `.agents/codex.md` first for how Claude-only steps (decision cards, threads, the merge desk) translate.

**Read-only until Seth approves.** The only writes are GitHub issues and issue comments, after his explicit OK on the table. Never edit repo files, push, merge, label, close PRs or delete anything. The repo wins over any note.
1. **Gather:** open PRs (state, draft, base, mergeable, the newest run of each check on the exact head); PRs merged since the last sweep and their `## Follow-ups`; all branches mapped to PRs (open/merged/closed/none) and whether the head moved after close; main's last green CI; plan files for open decisions; existing issues (open and closed). `git fetch origin` first; compare with `origin/main`.
2. **Extract candidates:** source, owner, what finishes it, protected actions involved.
3. **Verify each is still open** by file content on `origin/main`, not commit ids (squash merges make landed work look open). Check "green", "merged", "decided" claims; mark anything you can't check "unverified".
4. **Drop what landed** ("Already done"). **Dedupe** against issues (propose a comment instead of a duplicate).
5. **Propose a table:** title ("needs Seth" where it does), evidence, priority (P0 breaks main, a rules answer or a hard line; P1 soon; P2 whenever) with a reason, one milestone (a roadmap milestone, In-person co-pilot, or Later), owner, existing issue. Branches listed separately by group. No labels. If nothing is new, say so.
6. **Stop for approval.** File only approved rows (Problem with evidence, Done when, Verify by, Protected actions touched, Related). Branch deletes: a separate question per group; Codex lists them, Seth deletes.
7. **Report:** filed, commented, dropped, unverified, note-vs-repo mismatches. Issue bodies name files, PRs and section ids only, never book text.
**Codex notes:** Claude's version also reads Claude threads and project memory; Codex can't, so say those sources weren't checked.
