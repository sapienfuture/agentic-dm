# Player app — open items

Filed from the v2 player-rooms work (branches `feat/player-identity`,
`feat/rooms-backend`, `feat/player-shell`, `feat/remaining-rooms`). Each entry
says what is wrong, why it was not fixed in the branch that found it, and what
the fix needs to know.

## Settled

**Is an alias a secret? No — it is a display convenience.** Ruled 2026-09-09.
Canon entity ids are name-derived (`cos:rahadin`) and triply load-bearing: a
dedup merge key, a prefix-as-scope in fifteen files, and the `/e/{id}` URL
contract. Making them opaque is a week of translation-boundary work, and it
buys a guarantee the book itself defeats -- a player who wants to know who The
Dusk Elf is can read Curse of Strahd. So the id in the URL stays.

What that ruling does NOT excuse: the places the product already claims to mask
a name and fails to. Those are bugs under either answer, and they are real --
opening a revealed NPC's *neighbour* renders the true name as visible link
text, because `ENTITY_PLAYER`'s connections select `far.name` raw. Four more
sites have the same missed coalesce, and `/table/revealed` hands any player the
complete alias-to-truth mapping in one response. See
`docs/audits/alias-leak-surface.md`.

## The player boundary — closed

Done, 2026-09-09, branch `feat/player-boundary`. The audit of all 76 HTTP
routes found 14 leaking; two more turned up during the work — a `/portraits` →
`/asset/{id}` chain, and `inventory.OPEN` handing back true names on the WRITE
side that `PARTY_LEDGER` had just stopped handing back on the read side.

The Critical: `dm_only` returned early on an empty campaign, so a player token
that omitted one JSON field reached the DM's assistant with the whole book in
retrieval, on the DM's key. Verified by request before and after.

A CI tripwire now holds the line: a route that takes no `Request`, or takes one
and never asks it anything, fails the build. Its allow-list requires an argued
reason per entry, and both of its own guards refuse an emptied list.

## The membership axis — open, and the next thing worth doing here

`player.audience` returns PLAYER for a reader with no seat, so **every
player-shaped read answers any valid token for any campaign slug**. This is a
different axis from the one the boundary branch closed: that one was
player-vs-DM *within* a table, this one is reader-vs-table.

Two routes were closed because that branch's own surface reached them:
`/homebrew/campaigns` (narrowed to the reader's own tables) and `/table/log`
(whose ungated-by-design entry claimed a membership safety it could not
deliver). Everything else on this axis is open. The loudest remaining is
`/api/table/ask` — a stranger gets any table's revealed passages — and its
exemption entry now says so in as many words.

Deciding this properly means answering what a reader with no seat should see at
all, which is a design question rather than a patch. `roles.tables_for` already
exists as the predicate.

### Smaller, filed alongside

- `main.py`'s two routes sit outside both sweeps.
- `ALL_ROUTE_FILES` is hand-maintained with no test that it covers every router.
- The asset-id sweep walks module-level string constants only; the same Cypher
  inlined in a handler passes green. Proven by mutation, not supposed.
- `CALLER_CHECKS` matches a gate NAME appearing, not its result being used, so
  `_reader(http)` called and discarded still passes.
- `guard` auto-claims on first write, so an identified reader touching a
  real-but-unclaimed legacy slug can become its owner.
- Only four campaign pages gate on role client-side (`e/[id]`, `m/[id]`,
  `party`, `s/[id]`). `Shell` hides a DM tab from a player's nav but does not
  block direct navigation, so typing `/play` or `/settings` renders DM chrome.
  Not a data leak now the routes are shaped, but the client has no consistent
  story about who a page is for.

## Blocked on data that does not exist yet

**Nothing mints a `:PC`.** This gates the Character room outright, and with it
per-character inventory: `pc_holds` is fixture-only, the Party roster shows
seats rather than characters, and no HP exists anywhere in the graph. Two
recorded over-cuts in `PROVENANCE_PLAYER` resolve themselves the day a PC
exists — both are noted in `backend/campaign/inventory.py` beside the query.

**D&D Beyond cannot serve this table's sheets.** Four of five characters are
403 private; an authenticated scrape returns race, class and abilities only.
The Character room needs `PythonAlchemist/ddb-mcp` extended with a full-sheet
scraper first.

## Smaller, well-understood

**`cast/page.tsx:61` and `maps/page.tsx:49` hardcode a player tab.** The mirror
of the fixed `e/[id]` / `s/[id]` bug wearing the other hat: a DM who reaches
either room by URL sees nothing lit. No DM-facing link points at these routes,
which is why the impact is lower — the fix is the same `runs === true` branch.

**The `⌘K` gesture has no on-screen affordance.** `AskOverlay` mounts on every
campaign screen for both roles, and nothing anywhere tells a player it is
there. A chip in the header is the obvious answer.

**The legacy-session migration is unrun, and it shows on screen.** Tonight
renders the one un-closed session in `p13-home` as a bare "#1" with no title,
and `sessions()` reads `closed_at IS NULL AS open` — so the table looks like it
is mid-session. The fix already exists and is dry-run by default:
`PYTHONPATH=. .venv/bin/python backend/scripts/close_legacy_sessions.py --campaign p13-home`
prints the plan; `--apply` performs it. **Left for the DM deliberately** — the
session is still `status: 'planned'` and the script's own docstring says
`closed_at` is a fact a DM asserts, not one a script infers.

**The Character room does not exist, and stale apparatus is in the way.**
`link_player_to_character` and `get_player_characters` in
`backend/graph/operations.py` are dead code — nothing calls them — and they use
an older `:Entity {entity_type:'PC'}` shape while the spec and `roles.py` both
want `:Entity:PC`. Three names exist for one idea: `PLAYS_IN` (seats),
`PLAYS_AS` (the dead code), and the spec's `PLAYS`. Reconcile before building.
