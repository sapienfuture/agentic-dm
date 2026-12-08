# Alias leak surface: every channel by which a player can recover the true name

Audited 2026-09-09, read-only, against `main` (b80ef4d). Threat model: a seated
player with a valid `tbl-` token and browser devtools, wanting to know who
"The Dusk Elf" (`cos:rahadin`, true name "Rahadin") really is. `ReaderGate`
(backend/api/main.py:26) admits ANY valid token to every `/api` route; per-route
narrowing is `dm_only` / `guard` / `player.audience`, so an ungated route is a
player-readable route.

Severity legend: **OUTRIGHT** = hands over the true name as a string;
**CONDITIONAL** = outright, but only once the DM has made a specific other
grant; **NARROWS** = does not print the name but shrinks the candidate set.

---

## Channel 1 — GET /table/revealed is ungated and returns true name + alias side by side

- **Where:** backend/api/routes/table.py:163-173 (`read_revealed` — takes no
  `Request`, so it *cannot* ask who is calling) running the `REVEALED` query at
  backend/player/reader.py:95-102, which returns
  `coalesce(t.name, t.heading) AS name` — the TRUE name — plus `as_name`.
- **A player receives:** one row per grant: `{id: "cos:rahadin", name:
  "Rahadin", as_name: "The Dusk Elf", at_session: ...}`. The complete
  alias→truth mapping for the whole campaign, in one response.
- **Reachable from the UI:** yes. `/c/{campaign}/told` (web/src/app/c/[campaign]/told/page.tsx:38-41
  → `tableAPI.revealed`, web/src/lib/api.ts:959) is a Next.js client page any
  player can navigate to by typing the URL; the server never checks the seat.
- **Severity: OUTRIGHT.** This is the single worst channel — it is the DM's own
  audit screen served to anyone with a token. Everything else in this file is
  moot while this exists.

## Channel 2 — entity ids are the name

- **Where:** every player payload and URL. `CAST_PLAYER` returns `e.id`
  (backend/player/reader.py:234), as do `ENTITY_PLAYER` (:116), `SEARCH_PLAYER`
  (table.py:625), `PINS_PLAYER` (maps.py), `LOG` (reader.py:347), retrieval
  anchors, and the link href `/c/{c}/e/cos:rahadin`
  (web/src/components/product/EntityProfile.tsx:266).
- **A player receives:** `cos:rahadin` in the URL bar, in view-source, in every
  JSON row. Canon ids are minted from names — backend/canon/writer.py:173
  `mint_id` → `cos:<name-slug>` or `cos:<chapter>:<key>-<name-slug>`.
- **Reachable from the UI:** yes — the URL bar, no devtools needed.
- **Severity: OUTRIGHT** (the slug spells the name). Known and escalated:
  reader.py:197-210 documents it, and tests/test_api/test_rooms.py:163
  (`test_the_cast_carries_no_trace_of_the_true_name`, strict xfail) is the
  waiting regression test.

## Channel 3 — ENTITY_PLAYER connections use `far.name`, never the grant's alias

- **Where:** backend/player/reader.py:136-148 — `other: far.name` /
  `other: near.name`. Both ends are correctly anchored on `REVEALED`, but the
  name of the far end is the node's true name, not `g.as_name`.
- **A player receives:** open the dossier of ANY revealed entity connected to
  the aliased one (e.g. Strahd, revealed under his own name, with
  `SERVES`/`LOYAL_TO` edges to Rahadin — who IS revealed, as The Dusk Elf) and
  the Connections rail returns `{other: "Rahadin", other_id: "cos:rahadin"}`.
- **Reachable from the UI:** yes, in **visible rendered text** —
  EntityProfile.tsx:269 renders `{c.other}` as the link label. This is the one
  channel that breaks the alias on screen, not just in the payload; the manual
  check missed it because it appears on the *neighbour's* page, not the Dusk
  Elf's own.
- **Severity: OUTRIGHT.** Contrast with `CAST_PLAYER` (:235) and `PINS_PLAYER`
  (maps.py, `CASE WHEN g.as_name...`), which both coalesce correctly — this
  query simply never got the same treatment for the far end.

## Channel 4 — SECTION_PLAYER ships true names in mentions, connections, and raw prose

- **Where:** backend/player/reader.py:158-185. For a revealed section:
  `s.text` raw; `mentions` carry `name: named.name` (true name) and
  `surface: coalesce(m.display_name, m.surface, named.name)` — the book's own
  surface form, i.e. the string "Rahadin" as printed in the prose; section
  `connections` carry `from: named.name`, `to: far.name`.
- **A player receives:** the full text of any revealed/public section, plus a
  mention list mapping `cos:rahadin` → "Rahadin" even where the visible page
  might restyle it.
- **Reachable from the UI:** yes — `/c/{campaign}/s/{id}`;
  SectionReader.tsx:486-495 underlines the raw text by `surface`, so if a
  revealed section's prose says "Rahadin", the page *displays* "Rahadin".
- **Severity: CONDITIONAL-OUTRIGHT.** Requires the DM to have revealed a
  section whose prose names the entity. Arguably that reveal *is* the
  disclosure — but the product never warns the DM that revealing "The
  Chamberlain's Office" un-aliases the Dusk Elf, and nothing masks the
  mention even though offsets + display_name exist to do it with.

## Channel 5 — ENTITY_PLAYER `named_in` quotes the sentence containing the name

- **Where:** backend/player/reader.py:114-134 (`named_in` returns raw
  `sec.text` + `m.offsets` for revealed sections), shaped by
  backend/campaign/reader.py:54 `entity_card` → `sentences_at` (:23), which
  quotes the sentence *around the offset of the mention* — by construction the
  sentence containing the true name.
- **A player receives:** on the aliased entity's own dossier, "Named in" quotes
  like "…Strahd's chamberlain, Rahadin, greets them coldly…" rendered visibly
  (EntityProfile.tsx:204 `{where.says[0]}`).
- **Reachable from the UI:** yes.
- **Severity: CONDITIONAL-OUTRIGHT.** Same trigger as channel 4 (a revealed
  section that names them); the quote machinery then aims directly at the name.

## Channel 6 — /ask retrieval quotes revealed prose verbatim

- **Where:** backend/api/routes/table.py:105-141 (`ask_what_we_know`, open to
  every seat by design) → backend/player/retrieval.py `GRANTED_PASSAGES`
  (:81) and `GRANTED_TEXT` (:104), both returning `s.text` raw.
- **A player receives:** passages "quoted exactly" — including the string
  "Rahadin" wherever revealed prose contains it. Ask "what do we know about
  the dusk elf's office" and the passage answers with the true name in it.
  The *anchors* are alias-correct (GRANTED_ENTITIES:60 replaces forms with
  `as_name` and deliberately refuses to let "Rahadin" anchor), and the `Alias`
  nodes/`forms` never reach the response — but the passage text undoes it.
- **Reachable from the UI:** yes (AskOverlay).
- **Severity: CONDITIONAL-OUTRIGHT**, same condition as 4/5. Note there is no
  LLM here (deliberately), so this is a pure quoting leak, not a model leak.

## Channel 7 — MAPS_PLAYER returns `place.name`, ignoring the alias

- **Where:** backend/api/routes/table.py:691-699 (`MAPS_PLAYER`):
  `RETURN ... place.id AS place_id, place.name AS place`. The pattern is
  correctly anchored on `REVEALED`, but unlike `PINS_PLAYER` (which coalesces
  `g.as_name`) it never reads the grant.
- **A player receives:** a LOCATION revealed under an alias ("the ruined
  tower") that has a map appears in the atlas as its true name ("Van Richten's
  Tower"), id included. `m.name` (DM-typed map name) rides along and often
  restates it.
- **Reachable from the UI:** yes — `/c/{campaign}/maps` sidebar.
- **Severity: OUTRIGHT** for aliased places with maps; silent otherwise.

## Channel 8 — PROVENANCE_PLAYER names holders by `holder.name`

- **Where:** backend/campaign/inventory.py:237-248 — item and holder gates are
  right (both anchored on party custody / `REVEALED`), but the row returns
  `holder.name` raw.
- **A player receives:** for an item the party holds or once held, every
  revealed holder in its history under their TRUE name — "held by: Rahadin,
  session 2-4" for the man they know as The Dusk Elf.
- **Reachable from the UI:** via the party/inventory surfaces
  (GET /table/inventory/provenance, table.py:902); trivially by request.
- **Severity: OUTRIGHT** when an aliased entity appears in a held item's
  history.

## Channel 9 — PARTY_LEDGER returns `item.name` raw

- **Where:** backend/campaign/inventory.py:95-103; served by
  table.py:878-899's player branch.
- **A player receives:** items are `:Entity` too, and an item revealed under an
  alias ("a strange amulet" for the Holy Symbol of Ravenkind) — or handed to
  the party *without ever being revealed* (`give` writes no grant) — shows its
  true `item.name` and name-derived `item_id` in the party's pockets.
- **Reachable from the UI:** yes — `/c/{campaign}/party`.
- **Severity: OUTRIGHT** for aliased/secret items; not an NPC-name channel.

## Channel 10 — POST /lab/find-elements has no `dm_only`

- **Where:** backend/api/routes/lab.py:346-399. `/chat` (:236) and `/generate`
  (:276) are gated; `find_elements` takes the `Request` and never checks it.
- **A player receives:** the route runs `CanonRetriever` — the DM's
  whole-book retriever, no revealed-closure — on a caller-chosen `subject`,
  then an LLM annotation over a caller-chosen `body` with those canon passages
  as context. POST `{subject: "the dusk elf chamberlain", body: "The dusk elf
  who serves the count", book: "cos"}` and the model, seeded with every
  Rahadin passage, can emit an element named "Rahadin" (ids resolved against
  canon). This is exactly the "model given the secret" failure reader.py:21-26
  forbids — reachable by any seat. Also burns the DM's OpenAI key.
- **Reachable from the UI:** hand-crafted request only (the lab UI is
  DM-facing, but the route is not).
- **Severity: OUTRIGHT** (model-mediated, so probabilistic — but the player
  controls the prompt and can retry).

## Channel 11 — GET /table/settings is ungated and returns the premise

- **Where:** backend/api/routes/table.py:252-258 (no `Request`) →
  backend/campaign/setup.py SETTINGS (:45-52), `coalesce(p.text,'') AS premise`.
- **A player receives:** the DM's premise prose — DM-authored text that
  routinely names the villain ("…in which Rahadin hunts the party…"). Also
  `owner` (the DM's reader id/email).
- **Reachable from the UI:** settings page is DM-facing; the route answers
  anyone.
- **Severity: NARROWS-to-OUTRIGHT**, entirely dependent on what the DM typed.

## Channel 12 — `role`/`blurb` and other DM/book-authored prose fields

- **Where:** `CAST_PLAYER` `blurb = e.role` (reader.py:239, argued at
  :211-215); `ENTITY_PLAYER` returns `e.role` raw (:122); `/elements` is
  dm_only but `role` also flows through search-result-adjacent shapes.
- **A player receives:** whatever the extractor or DM wrote — "npc · monster"
  is harmless; "Strahd's chamberlain" halves the candidate set; "the dusk elf
  Rahadin" (extractor output routinely restates names) is the name itself.
- **Reachable from the UI:** yes (Cast card, dossier).
- **Severity: NARROWS**, unbounded upward because the field is free prose that
  nobody audits against the alias.

## Channel 13 — identity metadata: labels, kind, plane, named_by_book, at_session

- **Where:** `ENTITY_PLAYER` (:122-124), `SEARCH_PLAYER` (table.py:625-630),
  `CAST_PLAYER` (:236-248), LOG (:343-356).
- **A player receives:** `labels` (e.g. a `MONSTER` label on "the kindly
  hermit"), `kind`, `plane: canon` ("this person is in the book" — cross-check
  the book's cast list), `named_by_book`, and the session the grant was made.
- **Reachable from the UI:** yes (rendered as the "npc · monster" line and
  provenance marks).
- **Severity: NARROWS.** `plane: canon` + labels + the book in `DRAWS_ON` is a
  strong join against a published cast list even before the id is read.

## Channel 14 — /table/portraits and /asset/{id} answer for any entity id

- **Where:** table.py:1201-1213 (`read_portraits` — no `Request`, no reveal
  check, runs assets.PORTRAITS for whatever `entity_id` is passed) and
  table.py:1180-1199 (`read_asset` — serves bytes for any asset id).
- **A player receives:** whether any entity — revealed or not — has portraits,
  and the images themselves. The book's art of Rahadin *visually* identifies
  him to anyone who owns the book; a generated portrait's existence confirms
  the DM is prepping that entity. (`prompt` — which embeds the true name via
  `imagining.prompt_for` — is stored on the Asset node but NOT returned by
  `PORTRAITS`, assets.py:62-66; that near-miss is worth a comment.)
- **Reachable from the UI:** the Cast card fetches portraits for revealed
  entities; arbitrary ids are hand-crafted only.
- **Severity: NARROWS** (visual identification; existence oracle for
  unrevealed entities).

---

## What is CLEAN (checked and holding)

- **`CAST_PLAYER` name, `PINS_PLAYER` name, `LOG` name, `SEARCH_PLAYER` name**
  — all coalesce `g.as_name` first (reader.py:235, :348; maps.py PINS_PLAYER;
  table.py:625). The `name` field guarantee is real everywhere.
- **`SEARCH_PLAYER`** anchors matching on `coalesce(g.as_name, e.name)`, so
  typing "Rahadin" into the player search box does NOT confirm he exists.
  (Side note, not a leak: because `GRANT` writes `as_name = ''` rather than
  null, `coalesce` returns `''` for un-aliased grants and those entities may
  be unfindable by name — a functional bug, opposite direction.)
- **`:Alias` nodes / `ALIAS_OF` / `USES_ALIAS`** — unreachable from player
  reads. Both entity queries exclude them via `PLUMBING` (reader.py:268-271);
  `GRANTED_ENTITIES` reads them only when NO `as_name` exists, and its `forms`
  never leave the server (the /ask response carries anchors' `name` only).
- **`invented`** — nulled for players (reader.py:130); absent from CAST.
- **DM instruments** — `/running-order`, `/elements`, `/session/diff`,
  `/session/touched`, `/lab/chat`, `/lab/generate` all `dm_only`.
  `/homebrew/entity` and `/homebrew/section` go through
  `entity_for`/`section_for` correctly.
- **Chapter withheld** from player passages (retrieval.py `_passage`).

## Ranked fix order (if aliases are to mean anything at all)

1. Gate `/table/revealed` (and `/table/settings`) on `dm_only` — one-line
   fixes; today they void every other guarantee.
2. Coalesce `g.as_name` at the four missed sites: ENTITY_PLAYER connections
   (both directions), SECTION_PLAYER mentions + connections, MAPS_PLAYER
   `place`, PROVENANCE_PLAYER `holder`, PARTY_LEDGER `item`. All are
   pattern-local query edits with the CAST_PLAYER idiom to copy.
3. Add `dm_only` to `/lab/find-elements`; add a reveal check to
   `/table/portraits`.
4. Decide the id question (below).
5. Decide the prose question: masking "Rahadin" inside revealed section text
   is offset-based redaction via the Mention triangle (offsets and
   display_name already exist) — buildable, but only covers occurrences the
   scan found; a missed mention leaks. Alternatively: warn the DM at reveal
   time ("this section names Rahadin — revealing it un-aliases The Dusk Elf"),
   which fits the product's person-in-the-loop philosophy better than silent
   redaction.

---

## The cost question: what would "aliases are SECRET" actually cost?

**Are ids name-derived everywhere?** Yes, universally:

- Canon: backend/canon/writer.py:173 `mint_id` → `cos:<name-slug>` or
  `cos:<chapter-slug>:<key>-<name-slug>`. The name IS the merge key (the
  docstring argues for it: dedup across chapters).
- Homebrew: backend/campaign/homebrew.py:224 `mint_id(slug, slugify(name))`,
  sections `hb:<slug>:<name-slug>#0` (:225, :1382).
- Infrastructure ids too: `maps.map_id` (`hb:<slug>:map-<name-slug>`),
  `inventory.party_id`, `setup.premise_id`, `sessions.session_id`.

**What assumes an id is stable and name-shaped?** The id is load-bearing in
three distinct ways:

1. **Merge/dedup key** — canon loading merges entities BY name-derived id;
   change the scheme and re-ingestion doubles every node.
2. **Prefix-as-scope** — the rulebook-public test is
   `id STARTS WITH b.slug + ':'` (reader.py PUBLIC:70, retrieval.py
   PUBLIC_CLAUSE, table.py SEARCH, MAY_SEE) and campaign scope is the `hb:<slug>:`
   convention. 15 non-script backend files use `STARTS WITH` on ids;
   ~10 maintenance scripts more.
3. **API/URL contract** — `/e/{id}`, `/s/{id}`, `reveal`/`conceal` targets,
   `HOLDS`/`PINNED_ON`/`REVEALED` all address by id; `setup.rename`'s
   docstring already rules "renaming the slug is a migration, not a setting".

**So: migration or rendering change?** Re-minting ids as surrogates is a full
data migration (every node, every edge, every prefix-based scope rule
rewritten to properties, every bookmark broken) — weeks, high risk, and it
fights the ingestion design. **Don't.** The viable shape is a *translation
boundary*: keep internal ids, and have the player views speak opaque handles —
e.g. a random `handle` minted on the `REVEALED` edge at grant time (the grant
is already the one place aliasing lives), returned wherever player queries now
return `e.id`, accepted by `/entity`, `/section`, `/portraits`, pins and
provenance lookups via one handle→id resolution in `player/reader.py`, with
the frontend linking `/e/{handle}`. That touches: the 6 player queries in
reader.py, the player branches of ~8 routes in table.py, retrieval anchors,
2 frontend link sites + the `/e/[id]` page loader, one backfill script for
existing grants, and flips the xfail green. Estimate: **2-4 focused days**, no
graph migration, DM views untouched.

**Total cost of "aliases are secret":** the quick gates and coalesces (items
1-3 above, ~a day) + the handle boundary (2-4 days) + the prose problem, which
is the open-ended part — quoted book text is the product's core promise
("quoted, never summarised"), and redacting it is both philosophically against
the grain and only as good as the mention scan. And the ceiling is real:
labels + plane + the book on the shelf identify a canon NPC to a motivated
player regardless (the player can just read Curse of Strahd).

**Verdict:** "secret against a casual devtools user" is affordable (~1 week
all-in) and worth doing if aliases matter at all — today the feature is
security theater, defeated by one ungated GET. "Secret against a motivated
player" is not achievable for canon entities without redacting the book
itself; for **homebrew** entities (whose prose the DM controls) full secrecy
is achievable with the same week of work. Recommend: do items 1-3 regardless
of the ruling (they are bugs against the *existing* documented guarantee),
then decide the handle layer; write the ruling down in reader.py either way.
