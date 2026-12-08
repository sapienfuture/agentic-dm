---
title: api notes
---
# api notes

Bug history, measurements and design decisions moved out of `backend/api` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [canon](canon.md) · [campaign](campaign.md) · [agents](agents.md) · [scripts](scripts.md) · [web](web.md)

- backend/api/auth.py: `identify` used to skip the account lookup when `_ACCOUNTS_EXIST` was False; a boot that raced Neo4j then refused every account token until restart. Removed.
- backend/api/auth.py: `gated()`'s priming retry once sat below `if readers(): return True`, so it never ran on hybrid (env tokens + accounts) deployments. Now it runs first.
- backend/api/auth.py: a failed prime used to leave the gate open, on the argument that a down graph can't serve text; that missed the window (up to `_PRIME_RETRY_SECONDS`) after recovery. So `_PRIME_FAILED` now fails closed.
- backend/api/routes/access.py: an `/auth/register` route was removed because it handed out reader credentials to anyone. Accounts come only from invites.
- backend/api/main.py: there used to be eleven routers; seven queried a schema the DB lacks (`entity_type` on 0 of 3,147 entities) and returned `[]`. Only lab/homebrew/table/access remain.
- backend/api/routes/lab.py: lab sessions once shared the id `'lab'` across all readers (mixed histories). Each browser now mints its own, hence the LRU cap.
- backend/api/routes/lab.py: `suggest_anchor` is right about 4 in 10 times on the hand-authored cases, which is why `place_it` refines it.
- backend/api/routes/homebrew.py (derive-edges): declaring edges while writing put 37-51% outside the type table, and reading finished prose brought that to 27%. Asking only for relationships (instead of reusing `annotate`) raised one section from 3 proposals to 7.
- backend/api/routes/homebrew.py (reject-edge): 2,145 proposed edges vs 593 accepted and 7 authored, with no reject verdict, so deleted guesses kept coming back.
- backend/api/routes/table.py (search): the old mention scan produced 332 cross-book mentions, which is why search is scoped by `DRAWS_ON`.
- backend/api/routes/table.py `/log`, `/inventory/provenance`: both once took no Request and served any token. Membership and both-ends gates were added later.
