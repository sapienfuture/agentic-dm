---
title: campaign notes
---
# campaign notes

Bug history, measurements and design decisions moved out of `backend/campaign and backend/player` comments in the D3 comment trim (2026-12-08). The code keeps the rule; this keeps the story.

Related: [index](README.md) · [canon](canon.md) · [agents](agents.md) · [api](api.md) · [scripts](scripts.md) · [web](web.md)

- backend/campaign/homebrew.py `split_by_origin`: added after the model put campaign-only claims (a "corsair" scene the DM wrote; the word is in neither book) under "From the book". Plane is now derived from each citation, never asked of the model.
- backend/campaign/homebrew.py `delete`: used to `DETACH DELETE` the shared `:Alias`. That broke name resolution for another campaign's scene with the same title, and it could break a canon name too.
- backend/campaign/homebrew.py `derive_edges`: the LEADS->MEMBER_OF synonym wrote "captain MEMBER_OF Corsair Skirmisher" until the domain/range check (`report_edges`) was added. `plan_edges` once found 4 of 22 declared edges pointing the wrong way.
- backend/campaign/homebrew.py `write`/`expand`: `expands` was once read as "the section `expand` made", so 7 written-up scenes showed as "still just a name".
- backend/campaign/store.py `delete_campaign`: before it existed, an abandoned campaign left 542 `NEXT` links between canon sections.
- backend/campaign/chain.py `integrity(expected=...)`: a partly applied move in testing went 5 sections in, 4 out, and passed the pointer checks.
- backend/campaign/identity.py: hashing before the email-exists check and `_DUMMY_HASH` both close a timing oracle that would reveal which accounts exist. `CLAIM_INVITE` uses a uniqueness constraint on `:InviteClaim` because MATCH...SET spent races.

- backend/player/reader.py: `may_see` used to load every granted id and test membership; it moved to a graph query once rulebooks made entities public without grants.
- backend/player/reader.py: CAST_PLAYER `blurb` used to read `coalesce(e.blurb, e.role, '')`; no writer ever set `blurb`, so it is `e.role` only.
- backend/player/reader.py: alias-in-id ruling 2026-09-09: a surrogate-handle layer for canon ids was priced and declined (players own the book).
- backend/campaign/roles.py: seated-`dm` (co-DM) role removed: a non-owner seated as `dm` was refused ordinary DM writes but could write other players' vitals via `role_of`; `runs_a_table` had a matching seat branch. Legacy `dm` rows now read as PLAYER.
- backend/campaign/roles.py: `tables_for` moved from `homebrew.MY_TABLES`, which relied on a Python `if reader:` guard instead of one in the query.
- backend/campaign/inventory.py: PROVENANCE_PLAYER item gate was added after a player could name any item id (obtainable via SEARCH_PLAYER) and learn a revealed NPC's custody; OPEN_PLAYER closed the same alias leak on the write response.
- backend/campaign/inventory.py: CLOSE once passed NULL to `until_session`, which removes the property and closed nothing (item open under two holders).
- backend/campaign/invariants.py: the campaign-plane-debris checks came from four defects in one week (canon-canon edges left by section delete, canon mentions left, 542 `NEXT` links left by campaign delete, a sweep missing mentions lacking either edge). 573 dangling mentions once came from test fixtures.
- backend/campaign/invariants.py: UNSUPPORTED_ENTITIES first measured 154 of 2,213 canon entities (144 kftgv, 10 cos); the first version failed on all of them and the DM ruled many worth keeping, hence the `named_by_book` mark.
- backend/campaign/invariants.py: CROSS_BOOK_MENTIONS: `_known_entities` filtered on plane only, producing 332 kftgv mentions of cos entities (`cos:key` 82, `cos:light` 47).
- backend/campaign/cluster.py: forty generations measured element agreement 0.78 and edge agreement 0.64 with 27% type-impossible edges; edges became plannable once `report_edges` filters them and a DM ticks each. 4 of 22 declared edges were reversible (legal the other way round).
- backend/campaign/cluster.py: `_kind_of` replaced a module-global `_REUSED_KINDS` dict the route mutated per request (grew forever, raced, went stale).
- backend/campaign/model.py: REJECTED added when 2,145 proposed edges stood against 593 accepted and 7 authored, with deleted guesses re-proposed on each derive run.
- backend/campaign/sessions.py: `transcript/processor.py` minted `session_<uuid4>` ids with no campaign, invisible to ORPHANED_NODES.
