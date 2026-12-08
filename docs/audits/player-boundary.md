# Player/DM boundary audit — full HTTP surface

Date: 2026-09-09. Read-only audit of `backend/api/routes/` (access.py, homebrew.py, lab.py, table.py)
plus the two health routes in `backend/api/main.py`. 76 routes in `routes/`.

Mechanics recap: `ReaderGate` (main.py) authenticates *that* you are somebody; it stamps
`scope["reader"]`. Role (DM vs player) is only checked when a route explicitly asks —
via `homebrew.guard` (ownership; also auto-claims), `homebrew.dm_only`
(audience check), `player.audience`/`entity_for`/`section_for`, or `table._for_player`.
A route with no `Request` parameter cannot ask, and serves everyone the same
(DM-shaped) payload. `ReaderGate` alone is NOT a player gate.

Classification key:
- **GATED** — correctly role-gated (or write-guarded by ownership)
- **HARMLESS** — ungated (or open by design) but leaks nothing a player shouldn't have
- **LEAKING** — a seated player (valid token, player role) gets DM material, PII,
  a write they shouldn't have, or the DM's model spend

## The systemic hole: `dm_only` fails OPEN on empty campaign

`backend/api/routes/homebrew.py` line ~340:

```python
def dm_only(http: Request, campaign: str, why: str = WHY_DM_ONLY) -> None:
    ...
    if not campaign:
        return
```

Any `dm_only`-gated route whose `campaign` is caller-supplied and optional is ungated
when the caller simply omits/empties it. This is exactly the `!== false` class of bug the
codebase's own rule forbids (unknown must fail closed) — the backend analogue. It is
live-exploitable on `/api/lab/chat` and `/api/lab/generate` (below). The
`InviteRequest` docstring in table.py even calls this early-return "a landmine on the
next route"; the lab routes are that next route.

(Frontend note: `web/src/lib/role.ts` consumers were swept — every `useRuns` gate is
`=== true` or a null-falsy check that fails closed; the only `!== false` strings are
comments/tests warning against it. No frontend violations found.)

---

## Route-by-route

### access.py (no prefix; outside ReaderGate by design) — 3 routes
| Route | Request? | Gate | Player gets | Class |
|---|---|---|---|---|
| POST `/auth/login` | no | open by design | token for own account; single 401 message avoids enumeration | HARMLESS |
| GET `/invite/{code}` | no | open by design; needs DM-minted code | invite metadata | HARMLESS |
| POST `/invite/{code}/accept` | no | code required, single-use | own account + seat | HARMLESS |

### main.py — 2 routes
GET `/` and GET `/health`: status only. HARMLESS. (Not counted in the 76.)

### lab.py (`/api/lab`) — 5 routes
| Route | Request? | Gate | Player gets | Class |
|---|---|---|---|---|
| GET `/config` | no | none | model list, prices, loaded books+chapter counts, seed example subjects | HARMLESS (mild metadata) |
| POST `/chat` | yes | `dm_only(http, request.campaign or "")` | **`campaign` is optional (default None). Omit it and `dm_only` early-returns: a seated player gets the full DM assistant — retrieval over the ENTIRE adventure book of their choosing (`book` is caller-picked: cos or kftgv), the DM system prompt, AND the agent's homebrew/graph tool loop (`dm_agent.py` wires `homebrew_tool.SCHEMA`, READ/REVISE/ARRANGE). "Who is Strahd, what is his weakness" answered from the book, on the DM's OpenAI bill.** | **LEAKING (critical)** |
| POST `/generate` | yes | same `dm_only(... or "")` | same bypass: generate NPC/quest/monster material seeded from whole-book retrieval, DM pays | **LEAKING (critical)** |
| POST `/find-elements` | yes | **none at all** — takes `Request` but never calls a gate | annotate arbitrary text with canon-retrieval context; output is mostly derived from caller's own body, but it is unmetered LLM spend on the DM's key and canon-linked edges come back | **LEAKING (spend/abuse)** |
| POST `/reset` | **no** | none | **an ungated WRITE**: `memory.forget` for any `session_id` — a player who learns/guesses a session id erases the DM's persistent lab memory (the subgraph that survives deploys). DoS of the DM's assistant. | **LEAKING (write)** |

### homebrew.py (`/api/homebrew`) — 21 routes
| Route | Request? | Gate | Player gets | Class |
|---|---|---|---|---|
| GET `/campaigns` | **no** | none | every table on the deployment: slug, name, books, homebrew section count — the existence and size of other people's games | **LEAKING** |
| GET `/running-order` | yes | `dm_only` (campaign required query param; `campaign=""` would early-return but the query then matches nothing) | 403 | GATED |
| POST `/plan-cluster` | **no** | none | dry-run write oracle: POST arbitrary element names for a real campaign, get back collisions against that campaign's existing entities and canon aliases — a probe for "does the DM have an NPC named X"; also ids that would be minted | **LEAKING** |
| POST `/store-cluster` | yes | `guard` | 403 | GATED |
| DELETE `/store-cluster` | yes | `guard` | 403 | GATED |
| POST `/store` | yes | `guard` | 403 | GATED |
| DELETE `/store` | yes | `guard` | 403 | GATED |
| GET `/elements` | yes | `dm_only` | 403 | GATED |
| GET `/section` | yes | `player.section_for` choke point (player query anchored on REVEALED/public) | only revealed/public prose; canon is DM-only here | GATED |
| POST `/draft-expansion` | **no** | none | **generate a full prose draft about ANY campaign entity by id (ids probeable via `/plan-cluster` or leaked elsewhere): the entity's name, role, and introducing scene are fed to the model and come back woven through the draft — unrevealed NPC/quest content, on the DM's OpenAI bill** | **LEAKING (high)** |
| POST `/expand` | yes | `guard` | 403 | GATED |
| GET `/entity` | yes | `player.entity_for` choke point | only revealed/public; alias (`as_name`) honored; `invented` withheld | GATED |
| POST `/role` | yes | `guard` | 403 | GATED |
| POST `/reject-edge` | yes | `guard` | 403 | GATED |
| POST `/derive-edges` | yes | `guard` | 403 | GATED |
| POST `/nest` | yes | `guard` | 403 | GATED |
| POST `/rescan` | yes | `guard` | 403 | GATED |
| POST `/edit` | yes | `guard` | 403 | GATED |
| POST `/skip` | yes | `guard` | 403 | GATED |
| POST `/unskip` | yes | `guard` | 403 | GATED |
| POST `/move` | yes | `guard` | 403 | GATED |

### table.py (`/api/table`) — 47 routes
| Route | Request? | Gate | Player gets | Class |
|---|---|---|---|---|
| GET `/ask` | yes | narrow-for-everyone (`PlayerRetriever`, REVEALED-anchored, no model) | revealed passages only | GATED |
| GET `/revealed` | **no** | none | **the DM's audit: for every grant, the target's TRUE name (`coalesce(t.name, t.heading)`) beside `as_name` — an aliased reveal ("the coachman") is unmasked as `cos:strahd-von-zarovich` + "Strahd von Zarovich"; also which sections (scene headings) were granted. Verified live (200 to a player).** | **LEAKING (high)** |
| GET `/cast` | yes | player query for all seats | as_name-honoring cast | GATED |
| GET `/log` | no | safe by construction (grants only, as_name wins) | own log | HARMLESS |
| POST `/reveal` | yes | `guard` | 403 | GATED |
| DELETE `/reveal` | yes | `guard` | 403 | GATED |
| GET `/books` | no | none | book slugs/titles | HARMLESS |
| GET `/settings` | **no** | none | **`owner` (the DM's reader identity — an email for account-holders), full `books`, and the entire `premise` text (DM-authored prose, mention-scanned like any section). Verified live.** | **LEAKING** |
| POST `/create` | yes | `guard` | 403 (or claims an unowned slug — by design) | GATED |
| POST `/settings` | yes | `guard` | 403 | GATED |
| DELETE `/settings/book` | yes | `guard` | 403 | GATED |
| GET `/seats` | **no** | none | **the full roster: every `reader` string + role. `reader` IS the login email for account-seated players (`identity` keys accounts by email; `roles.SEATED` returns `p.reader`). PII of the whole table to any token, any campaign slug. Verified live.** | **LEAKING (PII)** |
| GET `/me` | yes | self-scoped | own reader+role | GATED |
| POST `/seat` | yes | `guard` | 403 | GATED |
| DELETE `/seat` | yes | `guard` | 403 | GATED |
| POST `/invite` | yes | `dm_only` (campaign `min_length=1` — the schema fix that keeps the early-return unreachable) | 403 | GATED |
| GET `/sessions` | **no** | none | every session's `title`, `held_on`, status, `planned`/`covered` counts — session titles are DM-chosen and can name unplayed material; `planned>covered` telegraphs "there is more tonight" | **LEAKING (mild)** |
| POST `/session` | yes | `guard` | 403 | GATED |
| POST `/session/close` | yes | `guard` | 403 — players cannot close the night | GATED |
| POST `/session/plan` | yes | `guard` | 403 | GATED |
| DELETE `/session/plan` | yes | `guard` | 403 | GATED |
| POST `/session/cover` | yes | `guard` | 403 | GATED |
| GET `/session/diff` | yes | `dm_only` | 403 | GATED |
| POST `/session/transcript` | yes | `guard` | 403 | GATED |
| GET `/session/touched` | yes | `dm_only` | 403 | GATED |
| GET `/search` | yes | audience-switched (SEARCH vs SEARCH_PLAYER) | revealed/public only, alias-honoring | GATED |
| GET `/maps` | yes | audience-switched (MAPS_PLAYER anchored on revealed place) | revealed places' maps only | GATED |
| POST `/map` | yes | `guard` | 403 | GATED |
| GET `/map/pins` | yes | `_for_player` (fail-closed: `role != DM` → player) | revealed pins; `preview` only narrows | GATED |
| POST `/map/pin` | yes | `guard` | 403 | GATED |
| DELETE `/map/pin` | yes | `guard` | 403 | GATED |
| POST `/map/reveal` | yes | `guard` | 403 | GATED |
| GET `/sittings` | **no** | none | **CONFIRMED (user's item 3): `scheduling.SITTINGS` returns `yes`/`no`/`maybe` as ARRAYS OF `p.reader` STRINGS — login emails for account-seated players — for every proposed evening. The frontend (`Sittings.tsx`) renders counts, but the payload ships the emails to every browser at the table, and to any curl with any player token for any campaign slug.** | **LEAKING (PII)** |
| POST `/sitting` | yes | `guard` | 403 | GATED |
| DELETE `/sitting` | yes | `guard` | 403 | GATED |
| POST `/sitting/answer` | yes | reader-scoped (answerer from seat, never body; 401 if unidentified). Can only set one property on own edge. Deliberately un-guarded and safe. | own RSVP | GATED |
| POST `/sitting/held` | yes | `guard` | 403 | GATED |
| GET `/inventory` | yes | audience-switched (`party_ledger` for players) | party's pockets only | GATED |
| GET `/inventory/provenance` | yes | audience-switched, double-anchored `PROVENANCE_PLAYER` | table-claimed items, revealed holders only | GATED |
| POST `/inventory/give` | yes | `_may_move` (seated role AND item is table's AND destination is table's; no auto-claim) | move party items between party hands | GATED |
| POST `/inventory/drop` | yes | `_may_move` (both ends checked) | drop party items | GATED |
| POST `/portrait/draft` | yes | `guard` | 403 | GATED |
| POST `/portrait/keep` | yes | `guard` | 403 | GATED |
| POST `/asset/upload` | yes | `guard` | 403 | GATED |
| GET `/asset/{asset_id}` | **no** | none | bytes for any asset id. Ids are `asset:<sha256[:32]>` — unguessable alone, **but `/portraits` (next row) hands the ids out**, so this is the second half of a leak chain. Also immutable-cached, so a once-leaked id is cached in the player's browser forever. | **LEAKING (chain)** |
| GET `/portraits` | **no** | none | **portrait asset ids + origin for ANY entity id — including unrevealed NPCs. Combined with `/asset/{id}`: a player fetches the DM's generated portrait of the campaign's secret villain. Portrait existence itself ("someone imagined `hb:p13:the-traitor`") is also a tell.** | **LEAKING** |

## Write-route verdict (item 4)

Every mutating route is guarded except:
- **`POST /api/lab/reset`** — ungated write (memory.forget for any session id). The one real write hole.
- `POST /sitting/answer` — deliberately ungated, correctly reader-scoped; can only set the caller's own RSVP edge. Fine.
- `/inventory/give|drop` — `_may_move` second door; both source and destination checked against the table's own predicate. Fine.
- `POST /plan-cluster` writes nothing but is an ungated read-oracle (listed above).
- `guard`'s auto-claim means a player POSTing a write against an UNOWNED slug becomes its
  owner — by design for the DM's first write, but it also means the first authenticated
  reader to touch a typo'd/unclaimed slug owns it. Not a player-boundary leak per se; noting it.

A player cannot reveal, conceal, seat, unseat, change settings, close sessions, or move
non-party inventory. All return 403 via `guard`.

## Item 5: fail-open comparisons

- Backend gates are fail-closed by shape (`role != DM` → player; `audience != DM` → 403)
  with ONE exception: **`dm_only`'s `if not campaign: return`** — the backend's `!== false`.
  Exploitable via `/lab/chat` and `/lab/generate` (optional `campaign`), latent on every
  other `dm_only` call site.
- Frontend: no live `!== false` gates found; all `useRuns` consumers use `=== true` or
  null-falsy checks that fail closed.

## Tallies

- Total routes audited: **76** (access 3, lab 5, homebrew 21, table 47) + 2 health routes.
- Correctly gated: **56**
- Ungated but harmless / open by design: **6** (`/auth/login`, `/invite/{code}`,
  `/invite/{code}/accept`, `/api/lab/config`, `/api/table/log`, `/api/table/books`)
- Leaking: **14** (`lab/chat`, `lab/generate`, `lab/find-elements`, `lab/reset`,
  `homebrew/campaigns`, `homebrew/plan-cluster`, `homebrew/draft-expansion`,
  `table/revealed`, `table/settings`, `table/seats`, `table/sessions`,
  `table/sittings`, `table/portraits`, `table/asset/{id}` as chain enabler)

## Fix order (cheapest-and-most-valuable first)

1. **`dm_only` fail-closed on empty campaign** — ~3-line change in
   `backend/api/routes/homebrew.py`: when `campaign` is empty AND `auth.reader_of(http)`
   is non-empty, raise 403 (keep the open-deployment pass when nobody is identified).
   Closes `/lab/chat` + `/lab/generate` (the critical whole-book leak) and every latent
   `campaign=""` edge at once. **One-line-class change.**
2. **`/lab/find-elements`** — add `dm_only(http, request.campaign or "", _ASSISTANT_IS_THE_DMS)`
   (works once #1 lands; `Request` already in the signature). **One-line change.**
3. **`GET /table/revealed`** — add `http: Request` + `dm_only(http, campaign, ...)`.
   It is explicitly the DM's audit; players have `/log` and `/cast`. **Route signature change.**
4. **`POST /homebrew/draft-expansion`** — add `http: Request` + `guard(http, request.campaign)`
   (it is the drafting flow, DM-only, and spends money). **Route signature change.**
5. **`GET /table/seats`** — add `http: Request` + `dm_only` (only the DM's settings screen
   reads it). If players ever need it, that becomes a data-shape change (role counts, no
   readers); today the gate suffices. **Route signature change.**
6. **`GET /table/sittings`** — add `http: Request`; DM keeps the arrays; player payload
   becomes `{yes: n, no: n, maybe: n, mine: "yes"|""}`. **Route signature + data-shape change**
   (and a small `Sittings.tsx` adjustment, which only renders counts anyway).
7. **`GET /table/settings`** — add `http: Request`; player shape drops `owner` (and
   `premise` unless the premise is ruled player-facing — decide explicitly). **Route
   signature + data-shape change.**
8. **`POST /lab/reset`** — add `http: Request`; refuse unidentified callers and namespace
   `session_id` by reader (or require the session's own reader). **Route signature +
   small logic change.**
9. **`GET /table/portraits`** — add `http: Request`; for non-DM audience, answer only when
   `player.may_see(...)` for the entity (one extra query). Closes the `/asset/{id}` chain
   without touching the asset route (its ids stay unguessable once nothing hands them out).
   **Route signature + logic change.**
10. **`POST /homebrew/plan-cluster`** — add `http: Request` + an ownership check WITHOUT
    the auto-claim (a dry run must not claim); either split `guard` or call
    `ownership.may_write` directly. **Route signature + small logic change.**
11. **`GET /homebrew/campaigns`** — add `http: Request`; filter to campaigns the reader
    owns or is seated at. **Route signature + query change.**
12. **`GET /table/sessions`** — add `http: Request`; player shape keeps number/held_on/open
    and drops `title` + `planned` (or accept as a documented mild leak). **Route signature
    + data-shape change.** Lowest urgency.

Each of 3–12 should land with a line in the auth-sweep test
(`tests/test_api/test_auth.py` enumerates the routing table) or a sibling
`test_every_read_route_knows_its_caller` so a future ungated route fails CI the day
it is added — the same pattern `test_every_write_route_is_guarded` already sets.
