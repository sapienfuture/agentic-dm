# Player Boundary Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every place the product already claims to gate a route or mask a name and fails to — the `dm_only` fail-open hole, eleven leaking routes, five missed `as_name` coalesces — and add a CI tripwire so the next ungated read route fails the day it is written.

**Architecture:** All fixes are pattern-local: routes gain a `Request` parameter and call the existing gates (`dm_only`, `guard`, `player.audience`, `player.may_see`), player payloads are narrowed at the route, and the player Cypher queries copy the `CAST_PLAYER` alias-coalesce idiom. One new helper (`roles.runs_a_table`) answers the one question the existing gates cannot: "is this reader a DM anywhere", needed because `campaign` is legitimately optional on the lab routes. No id re-minting, no data migration, no prose redaction — **the ruling of 2026-09-09 is that an alias is a display convenience, not a secret**: a name-derived entity id (`cos:rahadin`) in a URL or payload is accepted; a true name in a field the product renders as a *name* is the bug.

**Tech Stack:** FastAPI (sync handlers, blocking Neo4j driver), Neo4j 5 Cypher, pytest; Next.js + vitest + `@testing-library/react` on the frontend.

**Spec:** `docs/superpowers/specs/2026-09-08-player-app-design.md` — plus the two verified audits this plan implements: `docs/audits/player-boundary.md` (route-by-route) and `docs/audits/alias-leak-surface.md` (channel-by-channel).

## Global Constraints

- Python 3.12; `ruff` with line-length 100, `select = ["E","F","I","UP"]`. Run `.venv/bin/python -m ruff check <touched files>` before every commit.
- The Neo4j driver is BLOCKING/sync. Route handlers here are plain `def` and call the driver directly — match what neighbouring routes already do; do not introduce `run_in_threadpool`.
- Frontend: vitest + `@testing-library/react`. `@testing-library/user-event` is NOT a dependency — use `fireEvent`.
- The role gate idiom is `runs === true`, NEVER `!== false`: an in-flight or unknown role must fail closed to the player view. The backend analogue: an empty/unknown campaign, reader, or role must fail closed too.
- `tests/test_api/test_auth.py` enumerates the app's routing table off `app.openapi()` and asserts every `/api` path 401s without a token. This plan adds no routes, so it must stay green untouched; if any step breaks it, the step is wrong.
- The DM's experience must not regress: seven tabs plus Lab, the full provenance audit, and **book-only Lab mode (`campaign: null`, sent by `web/src/components/ChatPane.tsx:116`) must keep working**.
- Tests: `.venv/bin/python -m pytest tests/ -q` (backend), `cd web && npm test` (frontend). **NEVER run these two concurrently** — they share a Neo4j instance and a parallel run corrupts fixture state.

## Orientation (read once before any task)

- `backend/api/main.py` — `ReaderGate` middleware authenticates *that* you are somebody and stamps `scope["reader"]`. It is NOT a role gate. A route with no `Request` parameter cannot ask who is calling and serves everyone the DM-shaped payload.
- `backend/api/auth.py` — `reader_of(request)` reads the stamped reader (`""` on the open deployment); `gated()` says whether this deployment refuses anonymous callers (True when `ACCESS_TOKENS` is set or accounts exist).
- `backend/api/routes/homebrew.py` — `guard(http, campaign)` = ownership check that also auto-claims an unowned slug; `dm_only(http, campaign, why)` = audience check via `player.audience`. **`dm_only` currently returns early on an empty campaign — that early return is the critical bug.**
- `backend/player/reader.py` — the one choke point for player reads. `CAST_PLAYER` shows the correct alias idiom: `CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END AS name`.
- `backend/campaign/roles.py` — seats. `role_of` returns `""` for the unseated; the campaign's `owner` is its DM without being seated.
- Test idioms to copy: `tests/test_player/test_gated_routes.py` (gated deployment, DM token `ana` / player token `ben`, campaign `pytest-gate-camp` owned by ana with ben seated as player); `tests/test_api/test_campaign_ownership.py` (AST sweep over route files — the write-route tripwire this plan gives a read sibling).

---

### Task 1: THE CRITICAL — `dm_only` fails closed on a missing campaign

`backend/api/routes/homebrew.py:359` reads `if not campaign: return`. `lab.py:236` (`/api/lab/chat`) and `:276` (`/api/lab/generate`) call `dm_only(http, request.campaign or "", ...)` where `campaign` defaults to `None` — verified live: a player token that simply omits `campaign` reaches the OpenAI call and gets whole-book retrieval on the DM's bill.

The fix is NOT naive fail-closed: `campaign: null` is the DM's book-only canon mode (`ChatPane.tsx:116`) and must keep working. The rule: **no campaign → allow if the deployment is ungated, or if this reader runs SOME table (owns a campaign, or sits in a `dm` chair at one); otherwise 403.**

**Files:**
- Modify: `backend/campaign/roles.py` (new query + function, after `SEATED`/`seated`)
- Modify: `backend/api/routes/homebrew.py:340-364` (the `dm_only` function)
- Test: `tests/test_campaign/test_roles.py` (append a class)
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Produces: `roles.runs_a_table(tx, *, reader: str) -> bool` — used again by nothing else in this plan, but Task 2's `/lab/reset` gate reaches it through `dm_only(http, "")`.
- Produces: the new `dm_only` empty-campaign behaviour, which Tasks 2 and later rely on (`dm_only(http, "")` is now a real gate, not a no-op).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_campaign/test_roles.py` (it already imports `pytest`, `roles`, and `neo4j_session` — check the top of the file and add any of these imports that are missing, keeping them sorted for ruff's `I`):

```python
class TestRunsATable:
    """The question a campaign-less surface asks: is this reader a DM at all."""

    PREFIX = "pytest-runsatable"
    SLUG = f"{PREFIX}-camp"
    UNOWNED = f"{PREFIX}-unowned"

    @pytest.fixture
    def graph(self):
        with neo4j_session() as session:
            def clean(s):
                for slug in (self.SLUG, self.UNOWNED):
                    s.run("MATCH (n) WHERE n.campaign = $c DETACH DELETE n",
                          {"c": slug}).consume()
                    s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                          {"c": slug}).consume()

            clean(session)
            session.run(
                # One owned table, and one whose owner is the EMPTY STRING --
                # the shape `ownership.owner_of` coalesces to, and the one an
                # anonymous reader must not be allowed to "own".
                "CREATE (:Campaign {slug:$slug, campaign:$slug, owner:'ana'}) "
                "CREATE (:Campaign {slug:$un, campaign:$un, owner:''})",
                {"slug": self.SLUG, "un": self.UNOWNED}).consume()
            session.execute_write(lambda tx: roles.seat(
                tx, slug=self.SLUG, reader="ben", role=roles.PLAYER))
            session.execute_write(lambda tx: roles.seat(
                tx, slug=self.SLUG, reader="cody", role=roles.DM))
            yield session
            clean(session)

    def test_an_owner_runs_a_table(self, graph):
        assert roles.runs_a_table(graph, reader="ana") is True

    def test_a_seated_dm_runs_a_table_without_owning_one(self, graph):
        assert roles.runs_a_table(graph, reader="cody") is True

    def test_a_seated_player_runs_nothing(self, graph):
        assert roles.runs_a_table(graph, reader="ben") is False

    def test_a_stranger_runs_nothing(self, graph):
        assert roles.runs_a_table(graph, reader="nobody-here") is False

    def test_an_empty_reader_runs_nothing(self, graph):
        """`''` is what `reader_of` returns on the open deployment, and a
        campaign's `owner` can BE `''` -- the two must never match."""
        assert roles.runs_a_table(graph, reader="") is False

    def test_the_query_itself_refuses_the_empty_reader(self, graph):
        """Belt AND braces: even a caller that skips the Python guard must not
        match the empty-owner campaign."""
        row = graph.run(roles.RUNS_A_TABLE, {"reader": ""}).single()
        assert bool(row["runs"]) is False
```

Append to `tests/test_player/test_gated_routes.py`:

```python
class _Req:
    """The one thing `auth.reader_of` reads off a request."""

    def __init__(self, reader: str):
        self.scope = {"reader": reader}


class TestOmittingTheCampaignIsNotAWayIn:
    """`dm_only` used to return early on an empty campaign; `campaign` is
    OPTIONAL on the lab routes, so a player who omitted the field got the
    whole-book assistant on the DM's bill. Verified live before this fix."""

    def test_a_player_omitting_the_campaign_is_still_refused(self, table):
        got = _as(PLAYER_TOKEN).post("/api/lab/chat", json={
            "message": "who is Strahd, what is his weakness?",
            "session_id": f"{PREFIX}-no-campaign"})
        assert got.status_code == 403
        assert "Strahd" not in got.json()["detail"]

    def test_generate_is_closed_the_same_way(self, table):
        got = _as(PLAYER_TOKEN).post("/api/lab/generate", json={
            "kind": "npc", "subject": "the dusk elf"})
        assert got.status_code == 403

    def test_the_dm_keeps_book_only_mode(self, table):
        """`campaign: null` is what ChatPane sends for canon-only chat; the
        gate must pass the DM without a table named. Called directly so the
        test proves the GATE and never spends a model call."""
        from backend.api.routes.homebrew import dm_only

        dm_only(_Req("ana"), "")  # ana owns the table; must not raise

    def test_a_seated_dm_who_owns_nothing_also_passes(self, table):
        from backend.api.routes.homebrew import dm_only

        with neo4j_session() as s:
            s.execute_write(lambda tx: roles.seat(
                tx, slug=SLUG, reader="cody", role=roles.DM))
        dm_only(_Req("cody"), "")  # must not raise

    def test_the_open_deployment_is_untouched(self, monkeypatch):
        """No tokens, no accounts: one person at the machine, running their
        own game. The same pinning idiom `test_auth.py`'s `open_` fixture
        argues for."""
        from backend.api.routes.homebrew import dm_only

        monkeypatch.setattr(settings, "access_tokens", "")
        monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
        monkeypatch.setattr(auth, "_PRIMED", True)
        dm_only(_Req(""), "")  # must not raise
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_campaign/test_roles.py::TestRunsATable tests/test_player/test_gated_routes.py::TestOmittingTheCampaignIsNotAWayIn -q`
Expected: FAIL — `AttributeError: module ... has no attribute 'runs_a_table'` for the first file; for the second, the two player POSTs do NOT 403 (they 500 against the missing OpenAI key, which is the leak reaching the model).

- [ ] **Step 3: Add `runs_a_table` to `backend/campaign/roles.py`**

Insert after the `seated` function (keep `UNSEAT`'s block intact):

```python
RUNS_A_TABLE = """
RETURN EXISTS {
  MATCH (c:Campaign) WHERE c.owner = $reader AND c.owner <> ''
} OR EXISTS {
  MATCH (:Player {reader:$reader})-[r:PLAYS_IN]->(:Campaign)
  WHERE r.role = 'dm'
} AS runs
"""


def runs_a_table(tx, *, reader: str) -> bool:
    """Whether this reader runs SOME table: owns a campaign, or sits in a
    `dm` chair at one.

    THE QUESTION A CAMPAIGN-LESS SURFACE ASKS. `homebrew.dm_only` gates lab
    routes whose `campaign` is legitimately optional -- book-only canon mode
    -- so "are you the DM of this table" has no table to be asked about. The
    honest substitute is "are you a DM at all on this deployment".

    AN EMPTY READER RUNS NOTHING, in Python AND in the query. `''` is what
    `auth.reader_of` returns when nobody was identified, and a campaign's
    `owner` is coalesced to `''` by `ownership.owner_of` -- without both
    guards an anonymous caller would "own" every unclaimed table. The
    `c.owner <> ''` clause keeps the query safe even for a caller that
    skips this function.
    """
    if not reader:
        return False
    row = tx.run(RUNS_A_TABLE, {"reader": reader}).single()
    return bool(row and row["runs"])
```

- [ ] **Step 4: Rewrite `dm_only` in `backend/api/routes/homebrew.py`**

Replace the whole function body (keep the existing docstring paragraphs — THE ASSISTANT READS THE WHOLE BOOK / CLOSED, NOT FILTERED / A DM IS UNAFFECTED — and add the new one):

```python
def dm_only(http: Request, campaign: str, why: str = WHY_DM_ONLY) -> None:
    """Refuse a surface that has not been taught to keep a secret.

    THE ASSISTANT READS THE WHOLE BOOK. Retrieval seeds itself from canon and
    the campaign plane together, and there is no revealed-closure path through
    it yet -- so a player asking "who is Strahd" would be answered out of the
    book, gated screens or not.

    CLOSED, NOT FILTERED. A model given the secret and asked not to say it has
    already been given the secret: it shapes the prose around it, declines in a
    way that confirms it, or leaks it under mild rephrasing. Refusing the
    surface is the only honest state until generation can be SEEDED from
    `player.visible_ids`, which now exists for exactly that.

    NO CAMPAIGN IS NOT NO GATE. This used to return early on an empty
    campaign, and `campaign` is OPTIONAL on the lab routes -- book-only canon
    mode is a real DM mode -- so a player who simply omitted the field walked
    past the check: the backend's own `!== false`. Failing closed outright
    would break canon-only chat for every DM instead, so the rule is: an empty
    campaign is allowed for a reader who RUNS some table (owns a campaign, or
    sits in a `dm` chair at one -- `roles.runs_a_table`), and for the open
    deployment, where nobody is identified and there is one person at the
    machine. Everyone else is refused.

    A DM IS UNAFFECTED, and so is the open deployment.
    """
    from backend import player
    from backend.campaign import roles

    reader = auth.reader_of(http)
    if not campaign:
        if not auth.gated():
            return
        with read_only_session() as session:
            if not roles.runs_a_table(session, reader=reader):
                raise HTTPException(status_code=403, detail=why)
        return
    with read_only_session() as session:
        if player.audience(session, slug=campaign, reader=reader) != player.DM:
            raise HTTPException(status_code=403, detail=why)
```

- [ ] **Step 5: Run the new tests, then the full backend suite**

Run: `.venv/bin/python -m pytest tests/test_campaign/test_roles.py::TestRunsATable tests/test_player/test_gated_routes.py -q` — expected: PASS.
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass (the existing `/lab` tests run on the open deployment, where `gated()` is False and the new branch passes through; `/homebrew/running-order` with `campaign=""` now 403s for seated players and still answers DMs).

- [ ] **Step 6: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/campaign/roles.py backend/api/routes/homebrew.py \
  tests/test_campaign/test_roles.py tests/test_player/test_gated_routes.py
git add backend/campaign/roles.py backend/api/routes/homebrew.py \
  tests/test_campaign/test_roles.py tests/test_player/test_gated_routes.py
git commit -m "fix: an empty campaign no longer walks past dm_only"
```

---

### Task 2: Three routes become DM-only — `/lab/find-elements`, `/lab/reset`, `/table/revealed`

Audit fixes 2, 3 and 8. `find-elements` already takes the `Request` and never checks it (whole-book retrieval + LLM spend on the DM's key); `reset` is an ungated WRITE (`memory.forget` for any guessed session id — erases the DM's persistent lab memory); `/table/revealed` is the DM's own audit — every grant with the target's TRUE name beside its alias — served to any token (verified live, and the single worst alias channel).

**Files:**
- Modify: `backend/api/routes/lab.py` — `find_elements` (~line 346) and `reset` (~line 402)
- Modify: `backend/api/routes/table.py:163-173` — `read_revealed`
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Consumes: Task 1's `dm_only` empty-campaign rule (`reset` has no campaign at all, so it gates on `dm_only(http, "")` — "is this reader a DM anywhere / is the deployment open").
- Produces: all three handlers take `http: Request` (Task 8's tripwire counts on it).

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestTheDmsInstrumentsAreClosedToPlayers:
    def test_find_elements_is_refused(self, table):
        got = _as(PLAYER_TOKEN).post("/api/lab/find-elements", json={
            "body": "The dusk elf who serves the count",
            "subject": "the dusk elf", "campaign": SLUG})
        assert got.status_code == 403

    def test_find_elements_without_a_campaign_is_refused_too(self, table):
        got = _as(PLAYER_TOKEN).post("/api/lab/find-elements", json={
            "body": "The dusk elf who serves the count",
            "subject": "the dusk elf"})
        assert got.status_code == 403

    def test_a_player_cannot_reset_a_lab_session(self, table):
        """`memory.forget` for a guessed session id would erase the DM's
        persistent lab memory -- the one write hole the audit found."""
        got = _as(PLAYER_TOKEN).post(
            "/api/lab/reset", params={"session_id": "the-dms-session"})
        assert got.status_code == 403

    def test_the_dm_can_still_reset(self, table):
        got = _as(DM_TOKEN).post(
            "/api/lab/reset", params={"session_id": f"{PREFIX}-mine"})
        assert got.status_code == 200

    def test_the_reveal_audit_answers_the_dm_only(self, table):
        """`/revealed` returns the TRUE name beside every alias; it is the
        DM's audit of their own game. Players have /log and /cast."""
        _as(DM_TOKEN).post("/api/table/reveal", json={
            "campaign": SLUG, "target": STRAHD, "as_name": "the coachman"})
        got = _as(PLAYER_TOKEN).get(
            "/api/table/revealed", params={"campaign": SLUG})
        assert got.status_code == 403
        assert "Strahd" not in got.text
        assert _as(DM_TOKEN).get(
            "/api/table/revealed",
            params={"campaign": SLUG}).status_code == 200
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py::TestTheDmsInstrumentsAreClosedToPlayers -q`
Expected: FAIL — the player calls return 200/500, not 403.

- [ ] **Step 3: Gate the three routes**

In `backend/api/routes/lab.py`, first line of `find_elements`'s body (before `model = ...`):

```python
    dm_only(http, request.campaign or "", _ASSISTANT_IS_THE_DMS)
```

In the same file, change `reset`'s signature and add the gate as its first line:

```python
@router.post("/reset")
def reset(http: Request, session_id: str = "lab") -> dict:
    """Drop a session's history. The knobs are per-request, so nothing else.

    THE DM'S TO PRESS. This was the audit's one true write hole: no gate, so
    any token could `memory.forget` any guessed session id -- the subgraph
    that survives deploys, erased by a stranger. There is no campaign on a
    lab session, so the gate is `dm_only`'s campaign-less rule: a reader who
    runs some table, or the open deployment.
    """
    dm_only(http, "", "resetting a lab session is your DM's to do")
```

(keep the rest of the body unchanged).

In `backend/api/routes/table.py`, change `read_revealed`:

```python
@router.get("/revealed")
def read_revealed(http: Request, campaign: str) -> dict:
    """Everything this table has been shown.

    THE DM'S AUDIT OF THEIR OWN GAME, and the reason grants are positive: a
    list of what the players know is readable in one screen, while a list of
    what they do NOT know is the whole graph minus a set nobody can hold in
    their head.

    DM ONLY, because the audit's whole job is showing the TRUE name beside
    the alias -- `coalesce(t.name, t.heading)` next to `as_name`. A player's
    view of the same facts is /log and /cast, which honour the alias.
    """
    dm_only(http, campaign,
            "the reveal audit is your DM's. What your table has been shown "
            "is on the log and on the entity and scene pages.")
    with read_only_session() as session:
        return {"revealed": player.revealed(session, slug=campaign)}
```

Frontend note (no code change): `/c/{campaign}/told/page.tsx` calls `tableAPI.revealed` and already renders a caught error into its `failed` state — a player who types the URL now sees the refusal message, which is the intended behaviour.

- [ ] **Step 4: Run the tests, then the full backend suite**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py tests/test_api/test_lab.py tests/test_api/test_table.py -q` — expected: PASS (existing lab/table tests run open, where `dm_only` passes through).
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass.

- [ ] **Step 5: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/api/routes/lab.py backend/api/routes/table.py \
  tests/test_player/test_gated_routes.py
git add backend/api/routes/lab.py backend/api/routes/table.py \
  tests/test_player/test_gated_routes.py
git commit -m "fix: find-elements, lab reset and the reveal audit answer the DM only"
```

---

### Task 3: Ownership gates on homebrew — `/draft-expansion`, `/plan-cluster`, `/campaigns`

Audit fixes 4, 10, 11. `draft-expansion` generates prose about ANY campaign entity by id, feeding its name/role/scene to the model, on the DM's bill — it gets `guard` (it is the drafting flow). `plan-cluster` is a dry-run oracle ("does the DM have an NPC named X") — it needs an ownership check WITHOUT the auto-claim, because a dry run must not claim a slug. `/campaigns` lists every table on the deployment to any token — it narrows to the reader's own tables.

**Files:**
- Modify: `backend/api/routes/homebrew.py` — `campaigns` (~line 109), `plan_cluster_route` (~line 367), `draft_expansion` (~line 717), plus a new `may_touch` helper next to `guard`
- Modify: `tests/test_api/test_campaign_ownership.py` — `READ_ONLY_POSTS`, `OWNERSHIP_CHECKS`, one new earning test
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Produces: `may_touch(http: Request, campaign: str) -> None` in `homebrew.py` — raises 403 like `guard` but NEVER claims. Registered in the write-sweep's `OWNERSHIP_CHECKS`.
- Produces: `campaigns(http: Request)` — same response shape, filtered.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestHomebrewIsTheOwnersDesk:
    def test_a_player_cannot_draft_about_the_dms_entities(self, table):
        got = _as(PLAYER_TOKEN).post("/api/homebrew/draft-expansion", json={
            "campaign": SLUG, "entity_id": f"{PREFIX}:anything"})
        assert got.status_code == 403

    def test_a_player_cannot_probe_names_with_a_dry_run(self, table):
        """plan-cluster echoes collisions against the campaign's existing
        entities and canon aliases -- "does the DM have an NPC named X"."""
        got = _as(PLAYER_TOKEN).post("/api/homebrew/plan-cluster", json={
            "campaign": SLUG, "kind": "npc", "title": "Rahadin", "body": "x"})
        assert got.status_code == 403

    def test_the_dry_run_does_not_claim_an_unowned_slug(self, table):
        """`guard` auto-claims; a PREVIEW must not. A typo'd slug previewed
        once must not become the previewer's table."""
        from backend.campaign import ownership

        unowned = f"{PREFIX}-unclaimed"
        with neo4j_session() as s:
            s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                  {"c": unowned}).consume()
            s.run("CREATE (:Campaign {slug:$c, campaign:$c, name:'U'})",
                  {"c": unowned}).consume()
        got = _as(DM_TOKEN).post("/api/homebrew/plan-cluster", json={
            "campaign": unowned, "kind": "npc", "title": "Someone", "body": "x"})
        assert got.status_code == 200, got.text
        with neo4j_session() as s:
            owner = s.execute_read(
                lambda tx: ownership.owner_of(tx, unowned))
            s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                  {"c": unowned}).consume()
        assert owner == "", "a dry run claimed the slug"

    def test_a_player_sees_only_their_own_tables(self, table):
        other = f"{PREFIX}-other"
        with neo4j_session() as s:
            s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                  {"c": other}).consume()
            s.run("CREATE (:Campaign {slug:$c, campaign:$c, name:'O', "
                  "owner:'ana'})", {"c": other}).consume()
        found = _as(PLAYER_TOKEN).get("/api/homebrew/campaigns").json()
        slugs = [c["slug"] for c in found["campaigns"]]
        with neo4j_session() as s:
            s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                  {"c": other}).consume()
        assert SLUG in slugs, "a player's own table is theirs to see"
        assert other not in slugs, "somebody else's table leaked into the list"
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py::TestHomebrewIsTheOwnersDesk -q`
Expected: FAIL — 200s where 403s are asserted; the other-campaign slug appears in the list.

- [ ] **Step 3: Add `may_touch` and gate the routes in `backend/api/routes/homebrew.py`**

Insert directly below the `guard` function:

```python
def may_touch(http: Request, campaign: str) -> None:
    """Refuse a read-shaped probe of a table this reader may not write to.

    `guard` WITHOUT THE CLAIM. `plan-cluster` writes nothing -- the card calls
    it on every keystroke -- but it answers with collisions against the
    campaign's existing entities and canon aliases, which is a name oracle.
    The check is the same `ownership.may_write` rule `guard` applies; what is
    deliberately absent is the auto-claim, because a dry run against a typo'd
    or unclaimed slug must not hand its caller the table.
    """
    from backend.campaign import ownership

    reader = auth.reader_of(http)
    with read_only_session() as session:
        owner = ownership.owner_of(session, campaign)
    if not ownership.may_write(owner, reader):
        raise HTTPException(
            status_code=403,
            detail=f"{campaign!r} belongs to another reader",
        )
```

Gate `plan_cluster_route` (signature change + first line; keep docstring, add a line to it noting the gate):

```python
@router.post("/plan-cluster")
def plan_cluster_route(http: Request, request: ClusterRequest) -> dict:
    """What storing this WOULD do. Writes nothing.

    The card calls this on every edit -- a rename, a rejection, a collision
    resolved -- which is why `plan_cluster` is pure and why this reads rather
    than writes. It is the dry run, and `/store-cluster` is the apply.

    `may_touch`, NOT `guard`: the same ownership rule, minus the auto-claim a
    dry run must never make.
    """
    may_touch(http, request.campaign)
    return _plan_for(request).as_dict()
```

Gate `draft_expansion` (signature change + first line of the body):

```python
@router.post("/draft-expansion")
async def draft_expansion(http: Request, request: DraftRequest) -> dict:
```

and immediately inside, before the imports at the top of the body:

```python
    guard(http, request.campaign)
```

Rewrite `campaigns`:

```python
#: The tables this reader has any claim on: owned, or seated at (either
#: chair). `campaign` is a property on `:Player`, the shape `roles.SEAT`
#: writes.
MY_TABLES = """
MATCH (c:Campaign)
WHERE c.owner = $reader
   OR EXISTS { MATCH (:Player {reader:$reader, campaign:c.slug}) }
RETURN collect(c.slug) AS slugs
"""


@router.get("/campaigns")
def campaigns(http: Request) -> dict:
    """The campaigns this reader may see, with what each draws on.

    THE READER'S TABLES, NOT THE DEPLOYMENT'S. This listed every table on the
    deployment -- slug, name, books, homebrew section count: the existence
    and size of other people's games -- to any token. A seated player sees
    the tables they sit at; an owner sees their own; the open deployment
    (nobody identified) keeps the full list, because there is one person at
    the machine and the picker is theirs.
    """
    reader = auth.reader_of(http)
    try:
        with read_only_session() as session:
            found = store.read_campaigns(session)
            if reader:
                row = session.run(MY_TABLES, {"reader": reader}).single()
                mine = set(row["slugs"]) if row else set()
                found = [c for c in found if c.slug in mine]
            return {
                "campaigns": [
                    {
                        "slug": c.slug,
                        "name": c.name,
                        "books": list(c.books),
                        "sections": len(store.running_order(session, c.slug)),
                    }
                    for c in found
                ]
            }
    except Exception:  # noqa: BLE001 - a picker is not worth failing a page for
        logger.warning("could not list campaigns", exc_info=True)
        return {"campaigns": []}
```

- [ ] **Step 4: Update the write-route sweep in `tests/test_api/test_campaign_ownership.py`**

Replace the `READ_ONLY_POSTS` block:

```python
#: Empty since the fix round that gated the two former members: `plan-cluster`
#: now calls `may_touch` (ownership without the claim) and `draft-expansion`
#: calls `guard` -- both spend or disclose, so "read-only" stopped meaning
#: "free for everyone". Kept as a constant so the sweep's shape survives the
#: next route that genuinely belongs here, and every addition is argued.
READ_ONLY_POSTS: frozenset[str] = frozenset()
```

Add `"may_touch"` to `OWNERSHIP_CHECKS`:

```python
OWNERSHIP_CHECKS = frozenset({"guard", "dm_only", "_may_move", "may_touch"})
```

Append an earning test to `TestEveryWriteRouteIsGuarded` (the same argument as `_may_move`'s):

```python
    def test_may_touch_still_asks_the_ownership_question(self):
        """`may_touch` is in OWNERSHIP_CHECKS only because its body applies
        `ownership.may_write` and raises. Hollow it out and `plan-cluster`
        goes unguarded while the sweep stays green."""
        tree = ast.parse(
            Path("backend/api/routes/homebrew.py").read_text(encoding="utf-8"))
        bodies = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "may_touch"
        ]
        assert len(bodies) == 1, "may_touch is named in OWNERSHIP_CHECKS but not defined"
        names = {
            n.attr for n in ast.walk(bodies[0]) if isinstance(n, ast.Attribute)
        }
        assert "may_write" in names, (
            "may_touch no longer consults ownership.may_write")
```

- [ ] **Step 5: Run tests**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py tests/test_api/test_campaign_ownership.py -q` — expected: PASS.
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass (existing plan-cluster/draft-expansion tests run on the open deployment where `may_write("", "")` and `guard` both pass).

- [ ] **Step 6: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/api/routes/homebrew.py \
  tests/test_api/test_campaign_ownership.py tests/test_player/test_gated_routes.py
git add backend/api/routes/homebrew.py tests/test_api/test_campaign_ownership.py \
  tests/test_player/test_gated_routes.py
git commit -m "fix: homebrew's oracle, drafter and campaign list ask who is calling"
```

---

### Task 4: Player-shaped payloads for `/table/settings`, `/table/seats`, `/table/sessions`

Audit fixes 5, 7, 12. All three currently take no `Request` and serve the DM row to everyone.

**Rulings this task encodes:**
- **`settings.premise` is DM material and is dropped from the player shape.** The premise is DM-authored prose stored as a Section (`hb:<slug>:the-premise`), mention-scanned like any section, and routinely names the villain. Prose reaches a player through exactly one door in this product — a `REVEALED` grant — and settings must not be a second door. A DM who wants the premise read aloud reveals that section like any other. `owner` (the DM's login email for account deployments) is dropped for the same PII reason `/seats` is reshaped.
- **`/seats` gets a server-derived display name, not a `dm_only` gate.** The audit (written before the player Party room shipped) assumed only the DM's settings screen read it; `TableParty` in `web/src/app/c/[campaign]/party/page.tsx` now renders the roster for players, so gating the route would break a spec'd player room. The roster's client-side `atTable()` truncation becomes defence in depth rather than the only defence: the server sends players the local part in the same `reader` field (so the frontend needs no shape change), and the DM keeps full reader strings (the settings screen unseat flow needs the exact string).
- **`/sessions` player shape keeps `id`, `number`, `title`, `held_on`, `open` and drops `status`, `planned`, `covered`.** `planned > covered` telegraphs "there is more tonight" — that is the leak, closed. `title` is KEPT as a documented mild leak: the player Tonight room renders `session.title || 'Session N'` for every night the table sat through, and a title the DM typed for a played night is table-facing copy; the residual risk is a pre-opened future session whose title names unplayed material, which the docstring records as the DM's to mind.

**Files:**
- Modify: `backend/api/routes/table.py` — `read_settings` (~line 252), `list_seats` (~line 337) + new `_seat_name` helper, `list_sessions` (~line 417)
- Modify: `web/src/lib/api.ts` — `Settings` and `SessionRow` interfaces (fields become optional)
- Modify: `web/src/app/c/[campaign]/party/page.tsx` — update the two comments that call `/seats` an unfixed hole
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Produces: player `GET /table/settings` → `{slug, name, books}`; player `GET /table/seats` → `{seats: [{reader: <local part>, role}]}`; player `GET /table/sessions` → `{sessions: [{id, number, title, held_on, open}]}`. DM shapes unchanged.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestTheTableRecordIsShapedForTheSeat:
    def test_settings_drop_the_owner_and_the_premise(self, table):
        found = _as(PLAYER_TOKEN).get(
            "/api/table/settings", params={"campaign": SLUG}).json()
        assert found["slug"] == SLUG and found["name"] == "Gate"
        assert "owner" not in found, "the DM's login identity leaked"
        assert "premise" not in found, (
            "the premise is prose; prose goes through the grant door")

    def test_the_dm_keeps_owner_and_premise(self, table):
        found = _as(DM_TOKEN).get(
            "/api/table/settings", params={"campaign": SLUG}).json()
        assert found["owner"] == "ana" and "premise" in found

    def test_seats_show_a_player_the_local_part_only(self, table):
        with neo4j_session() as s:
            s.execute_write(lambda tx: roles.seat(
                tx, slug=SLUG, reader="kira@example.com", role=roles.PLAYER))
        got = _as(PLAYER_TOKEN).get(
            "/api/table/seats", params={"campaign": SLUG})
        assert "kira@example.com" not in got.text, "a teammate's email leaked"
        readers = [s["reader"] for s in got.json()["seats"]]
        assert "kira" in readers and "ben" in readers

    def test_the_dm_keeps_the_exact_reader_strings(self, table):
        """Unseating needs the exact string; truncating the DM's view would
        break their own settings screen."""
        with neo4j_session() as s:
            s.execute_write(lambda tx: roles.seat(
                tx, slug=SLUG, reader="kira@example.com", role=roles.PLAYER))
        readers = [s["reader"] for s in _as(DM_TOKEN).get(
            "/api/table/seats", params={"campaign": SLUG}).json()["seats"]]
        assert "kira@example.com" in readers

    def test_sessions_drop_the_dms_prep_signals(self, table):
        _as(DM_TOKEN).post("/api/table/session", json={"campaign": SLUG})
        rows = _as(PLAYER_TOKEN).get(
            "/api/table/sessions", params={"campaign": SLUG}).json()["sessions"]
        assert rows, "the session itself must still be listed"
        for row in rows:
            assert set(row) == {"id", "number", "title", "held_on", "open"}, (
                "planned/covered/status telegraph the DM's prep")

    def test_the_dm_keeps_the_counts(self, table):
        _as(DM_TOKEN).post("/api/table/session", json={"campaign": SLUG})
        rows = _as(DM_TOKEN).get(
            "/api/table/sessions", params={"campaign": SLUG}).json()["sessions"]
        assert "planned" in rows[0] and "covered" in rows[0]
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py::TestTheTableRecordIsShapedForTheSeat -q`
Expected: FAIL — owner/premise/emails/counts all present in the player payloads.

- [ ] **Step 3: Reshape the three routes in `backend/api/routes/table.py`**

```python
@router.get("/settings")
def read_settings(http: Request, campaign: str) -> dict:
    """The table's record, shaped for the chair that asked.

    THE PREMISE IS PROSE, AND PROSE GOES THROUGH THE GRANT DOOR. It is stored
    as a Section (`hb:<slug>:the-premise`), mention-scanned like any other,
    and routinely names the villain -- so it reaches a player the way any
    section does: by being REVEALED, never by riding along on settings.
    `owner` is the DM's login identity (an email on account deployments) and
    is nobody else's to read.
    """
    with read_only_session() as session:
        try:
            found = setup.settings(session, slug=campaign)
        except ValueError as bad:
            raise HTTPException(status_code=404, detail=str(bad)) from bad
        if player.audience(session, slug=campaign,
                           reader=_reader(http)) == player.DM:
            return found
    return {"slug": found["slug"], "name": found["name"],
            "books": found["books"]}
```

```python
def _seat_name(reader: str) -> str:
    """The name to put on a chair, for anyone who is not the DM.

    THE LOCAL PART, AND THE WHOLE STRING WHEN THERE IS NO `@` -- the same
    ruling `atTable` in `party/page.tsx` makes, moved to where the payload is
    shaped so the address never leaves the server. A roster needs to tell six
    people apart; the domain is contact information they did not publish to
    each other by sitting down. Two players sharing a local part collide into
    one label, which the client-side twin already accepted.
    """
    return reader.split("@", 1)[0]


@router.get("/seats")
def list_seats(http: Request, campaign: str) -> dict:
    """Everyone with a chair. The DM gets exact reader strings (unseating
    needs them); everyone else gets a display name -- see `_seat_name`."""
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
        seats = roles.seated(session, slug=campaign)
    if as_dm:
        return {"seats": seats}
    return {"seats": [
        {"reader": _seat_name(s["reader"]), "role": s["role"]}
        for s in seats]}
```

```python
@router.get("/sessions")
def list_sessions(http: Request, campaign: str) -> dict:
    """Every session, newest first -- with the DM's prep signals kept back
    from the seats that would read them as spoilers.

    `planned`/`covered`/`status` ARE THE DM'S DASHBOARD: `planned > covered`
    says "there is more tonight" before it happens. `title` STAYS, as a
    documented mild leak -- the player Tonight room renders it for every
    night the table sat through, and a played night's title is table-facing
    copy. A DM who titles an UNPLAYED session after its twist is naming the
    twist on a player surface, and that is theirs to mind.
    """
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=_reader(http)) == player.DM
        rows = sessions.sessions(session, slug=campaign)
    if as_dm:
        return {"sessions": rows}
    return {"sessions": [
        {"id": r["id"], "number": r["number"], "title": r["title"],
         "held_on": r["held_on"], "open": r["open"]}
        for r in rows]}
```

- [ ] **Step 4: Frontend types and comments**

In `web/src/lib/api.ts`, `Settings` interface: change `owner: string` to `owner?: string` and `premise: string` to `premise?: string`, each with a one-line comment `/** DM payload only. */`. In `SessionRow`: change `status: string`, `planned: number`, `covered: number` to optional (`status?: string` etc.) with the same comment, and add `open?: boolean` (the query has returned it all along; the type never listed it).

In `web/src/app/c/[campaign]/party/page.tsx`: update the roster comment block (~line 282) and the `atTable` docstring (~line 576) — the sentence "NOT A FIX FOR `/seats` ITSELF, which still hands the full address to anybody who asks; that hole is `list_seats` taking no `Request` at all, and it is filed rather than patched here" is no longer true. Replace with: `/seats` now derives the display name server-side for non-DM seats; `atTable` remains as defence in depth (and is a no-op on the local part it now receives).

- [ ] **Step 5: Run tests**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py tests/test_api/test_table.py -q` — expected: PASS (existing `test_the_seats_are_listed` and `test_the_settings_read_back` run open → DM shape, unchanged).
Then: `cd web && npm test` — expected: PASS (types only loosened; no behaviour change for existing mocks).
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass.

- [ ] **Step 6: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/api/routes/table.py tests/test_player/test_gated_routes.py
git add backend/api/routes/table.py web/src/lib/api.ts \
  "web/src/app/c/[campaign]/party/page.tsx" tests/test_player/test_gated_routes.py
git commit -m "fix: settings, seats and sessions are shaped for the seat that asked"
```

---

### Task 5: `/table/sittings` ships counts and `mine`, never the roster's emails

Audit fix 6, CONFIRMED live: `scheduling.SITTINGS` returns `yes`/`no`/`maybe` as arrays of `p.reader` strings — login emails for account-seated players — to every token. The frontend only ever renders counts, plus "is this MY answer" for the button state. So the payload becomes counts + `mine` for everyone, with the raw name lists in a DM-only `who` field.

(This deviates from the audit's literal "DM keeps the arrays" by moving them under `who`: one parse path for the component in both chairs, instead of a payload whose field types change with the caller's role.)

**Files:**
- Modify: `backend/api/routes/table.py` — `read_sittings` (~line 791)
- Modify: `web/src/lib/api.ts` — `Sitting` interface
- Modify: `web/src/components/product/Sittings.tsx` — `Bar`, the "N of M" line, the `aria-pressed` logic
- Modify: `web/src/components/product/__tests__/Tonight.test.tsx` — the `sitting()` factory
- Modify: `web/src/app/c/[campaign]/__tests__/page.test.tsx` — the inline sittings mock (~line 36)
- Modify: `tests/test_api/test_table.py:390` — `found["no"] == []` becomes `found["no"] == 0`
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Produces: `GET /table/sittings` → rows `{id, on, note, yes: int, no: int, maybe: int, seated, unanswered, mine: str}` for everyone; DM rows additionally carry `who: {yes: [...], no: [...], maybe: [...]}`. `scheduling.sittings` (the tx function) is unchanged.

- [ ] **Step 1: Write the failing backend tests**

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestSittingsCountWithoutNaming:
    def _sitting(self) -> str:
        return _as(DM_TOKEN).post("/api/table/sitting", json={
            "campaign": SLUG, "on": "2026-09-14"}).json()["id"]

    def test_a_player_gets_counts_and_their_own_answer(self, table):
        sitting = self._sitting()
        _as(PLAYER_TOKEN).post("/api/table/sitting/answer", json={
            "campaign": SLUG, "sitting": sitting, "answer": "yes"})
        row = _as(PLAYER_TOKEN).get(
            "/api/table/sittings", params={"campaign": SLUG}).json()["sittings"][0]
        assert row["yes"] == 1 and row["no"] == 0 and row["maybe"] == 0
        assert row["mine"] == "yes"
        assert "who" not in row, "the roster leaked into a player payload"

    def test_the_dm_still_sees_who_said_what(self, table):
        sitting = self._sitting()
        _as(PLAYER_TOKEN).post("/api/table/sitting/answer", json={
            "campaign": SLUG, "sitting": sitting, "answer": "no"})
        row = _as(DM_TOKEN).get(
            "/api/table/sittings", params={"campaign": SLUG}).json()["sittings"][0]
        assert row["who"]["no"] == ["ben"] and row["no"] == 1
```

Also update `tests/test_api/test_table.py` `test_silence_comes_back_as_its_own_number` (~line 390): change the assertion to

```python
        assert found["unanswered"] == 1 and found["no"] == 0
```

- [ ] **Step 2: Run to verify the new tests fail**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py::TestSittingsCountWithoutNaming "tests/test_api/test_table.py::TestScheduling" -q`
Expected: FAIL — arrays where numbers are asserted, and the reader strings present.

- [ ] **Step 3: Reshape the route**

Replace `read_sittings` in `backend/api/routes/table.py`:

```python
@router.get("/sittings")
def read_sittings(http: Request, campaign: str) -> dict:
    """Every proposed evening: counts for everyone, names for the DM.

    THE COUNTS ARE THE PRODUCT; THE NAMES ARE PII. `p.reader` is a login
    email for account-seated players, and the old payload shipped every
    answerer's address to every browser at the table -- while `Sittings.tsx`
    only ever rendered lengths. `mine` rides along so a player's buttons can
    show their own answer without the payload naming anybody else's, and
    silence still comes back as its own number.
    """
    reader = _reader(http)
    with read_only_session() as session:
        as_dm = player.audience(
            session, slug=campaign, reader=reader) == player.DM
        rows = scheduling.sittings(session, slug=campaign)
    shaped = []
    for row in rows:
        mine = next((a for a in ("yes", "no", "maybe")
                     if reader and reader in row[a]), "")
        one = {
            "id": row["id"], "on": row["on"], "note": row["note"],
            "yes": len(row["yes"]), "no": len(row["no"]),
            "maybe": len(row["maybe"]),
            "seated": row["seated"], "unanswered": row["unanswered"],
            "mine": mine,
        }
        if as_dm:
            one["who"] = {"yes": row["yes"], "no": row["no"],
                          "maybe": row["maybe"]}
        shaped.append(one)
    return {"sittings": shaped}
```

- [ ] **Step 4: Run backend tests**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py tests/test_api/test_table.py -q` — expected: PASS.

- [ ] **Step 5: Frontend — type, component, mocks**

`web/src/lib/api.ts`, replace the `Sitting` interface:

```ts
export interface Sitting {
  id: string
  on: string
  note: string
  yes: number
  no: number
  maybe: number
  seated: number
  /** Counted apart from `no`, always. Silence is not a refusal. */
  unanswered: number
  /** This reader's own answer, or `''`. The payload never names anyone else's. */
  mine: 'yes' | 'no' | 'maybe' | ''
  /** DM payload only: who said what. Absent from a player's rows. */
  who?: { yes: string[]; no: string[]; maybe: string[] }
}
```

`web/src/components/product/Sittings.tsx`:
- the count line: `{sitting.yes.length} of {sitting.seated}` → `{sitting.yes} of {sitting.seated}`
- the answer buttons: both `sitting[answer].includes(who.reader)` occurrences → `sitting.mine === answer` (the server derives "mine" from the seat, the same source of truth the buttons post to)
- `Bar`: `width(sitting.yes.length)` / `width(sitting.maybe.length)` / `width(sitting.no.length)` → `width(sitting.yes)` / `width(sitting.maybe)` / `width(sitting.no)`

`web/src/components/product/__tests__/Tonight.test.tsx`, the `sitting()` factory: `yes: [], no: [], maybe: [],` → `yes: 0, no: 0, maybe: 0, mine: '',`

`web/src/app/c/[campaign]/__tests__/page.test.tsx` (~line 36), the inline row: `yes: [], no: [], maybe: [], seated: 5, unanswered: 5,` → `yes: 0, no: 0, maybe: 0, mine: '', seated: 5, unanswered: 5,`

- [ ] **Step 6: Run frontend tests** (backend suite is idle — never concurrent)

Run: `cd web && npm test`
Expected: PASS, including the Tonight/page suites over the new shape.

- [ ] **Step 7: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/api/routes/table.py \
  tests/test_api/test_table.py tests/test_player/test_gated_routes.py
git add backend/api/routes/table.py web/src/lib/api.ts \
  web/src/components/product/Sittings.tsx \
  web/src/components/product/__tests__/Tonight.test.tsx \
  "web/src/app/c/[campaign]/__tests__/page.test.tsx" \
  tests/test_api/test_table.py tests/test_player/test_gated_routes.py
git commit -m "fix: sittings answer in counts, and name answerers to the DM only"
```

---

### Task 6: `/table/portraits` answers only for what this reader may see

Audit fix 9. `read_portraits` (table.py:1200) takes no `Request` and returns portrait asset ids + origin for ANY entity id — including unrevealed NPCs. Combined with `/asset/{id}` (which stays ungated: content-addressed, 256-bit ids, immutable-cached in player browsers), a player fetches the DM's generated portrait of the secret villain. Gating here closes the chain at the only place ids are handed out.

**Files:**
- Modify: `backend/api/routes/table.py` — `read_portraits` (~line 1200)
- Test: `tests/test_player/test_gated_routes.py` (append a class)

**Interfaces:**
- Consumes: `player.may_see(tx, *, slug, reader, target)` — already answers True for the DM audience, for `REVEALED` targets, and for rulebook-public ids; False otherwise.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestPortraitsAreNotAnOracle:
    def _portray(self):
        with neo4j_session() as s:
            s.run(
                "MATCH (e:Entity {id:$e}) "
                "MERGE (a:Asset {id:$a}) "
                "ON CREATE SET a.origin = 'imagined', a.campaign = $slug, "
                "  a.media_type = 'image/png', a.sha256 = 'pytestgatesha' "
                "MERGE (e)-[r:PORTRAYED_BY]->(a) SET r.campaign = $slug",
                {"e": STRAHD, "a": f"{PREFIX}:asset-1", "slug": SLUG},
            ).consume()

    def test_an_unrevealed_entitys_portraits_are_not_listed(self, table):
        """The empty answer is identical to "nobody drew this", so the route
        stops being an existence oracle for the DM's prep."""
        self._portray()
        got = _as(PLAYER_TOKEN).get("/api/table/portraits", params={
            "entity_id": STRAHD, "campaign": SLUG})
        assert got.status_code == 200
        assert got.json()["portraits"] == []

    def test_a_reveal_opens_the_gallery(self, table):
        self._portray()
        _as(DM_TOKEN).post("/api/table/reveal", json={
            "campaign": SLUG, "target": STRAHD, "as_name": "the coachman"})
        found = _as(PLAYER_TOKEN).get("/api/table/portraits", params={
            "entity_id": STRAHD, "campaign": SLUG}).json()["portraits"]
        assert [p["id"] for p in found] == [f"{PREFIX}:asset-1"]

    def test_the_dm_sees_them_regardless(self, table):
        self._portray()
        found = _as(DM_TOKEN).get("/api/table/portraits", params={
            "entity_id": STRAHD, "campaign": SLUG}).json()["portraits"]
        assert len(found) == 1
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py::TestPortraitsAreNotAnOracle -q`
Expected: FAIL — the unrevealed entity's portraits are listed to the player.

- [ ] **Step 3: Gate the route**

Replace `read_portraits` in `backend/api/routes/table.py`:

```python
@router.get("/portraits")
def read_portraits(http: Request, entity_id: str, campaign: str) -> dict:
    """Every picture of this entity that this reader may know exists.

    THE CAPTION TRAVELS WITH THE PICTURE. `assets.CAPTION` lives beside the
    property that decides it so the words a DM reads cannot drift from the
    origin they describe.

    ANSWERED THROUGH `may_see`, because a portrait listing is two leaks in
    one: the asset ids (which unlock `/asset/{id}`, whose 256-bit ids are
    unguessable only while nothing hands them out) and the bare existence of
    a portrait ("someone is imagining this entity"). An entity this reader
    may not see returns the same empty list as an entity nobody has drawn,
    so the route is an oracle for neither.
    """
    with read_only_session() as session:
        if not player.may_see(session, slug=campaign, reader=_reader(http),
                              target=entity_id):
            return {"portraits": []}
        found = assets.portraits(session, entity=entity_id, campaign=campaign)
    return {"portraits": [
        {**p, "caption": assets.CAPTION.get(p["origin"], p["origin"])}
        for p in found]}
```

- [ ] **Step 4: Run tests**

Run: `.venv/bin/python -m pytest tests/test_player/test_gated_routes.py tests/test_api/test_table.py -q` — expected: PASS (the existing portrait tests run open → DM audience → `may_see` True).
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass.

- [ ] **Step 5: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/api/routes/table.py tests/test_player/test_gated_routes.py
git add backend/api/routes/table.py tests/test_player/test_gated_routes.py
git commit -m "fix: portraits answer only for what the asking seat may see"
```

---

### Task 7: The five missed `as_name` coalesces

Alias-audit channels 3, 7, 8, 9 and the SECTION_PLAYER half of 4. Each query already anchors correctly on `REVEALED`; each then prints the node's true name instead of the grant's alias. The idiom to copy is `CAST_PLAYER`'s: `CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name ELSE e.name END`. (Raw prose text, mention `surface` strings that must match that prose, DM-typed map names, and free-prose `role`/`blurb` fields are all out of scope — prose redaction and the DM-warning are different plans.)

**Files:**
- Modify: `backend/player/reader.py` — `ENTITY_PLAYER` (connections, both directions) and `SECTION_PLAYER` (mentions + connections)
- Modify: `backend/api/routes/table.py` — `MAPS_PLAYER` (~line 691)
- Modify: `backend/campaign/inventory.py` — `PROVENANCE_PLAYER` (~line 237) and `PARTY_LEDGER` (~line 95)
- Test: `tests/test_player/test_visibility.py`, `tests/test_player/test_gated_routes.py`, `tests/test_campaign/test_inventory.py`

**Interfaces:** none new — five query edits, same row shapes, same field names.

- [ ] **Step 1: Write the failing tests**

Fixture ids below are deliberately NOT name-derived (`e-far`, not `…:rahadin`), so `"Rahadin" not in str(payload)` genuinely tests the name fields — under the ruling, a name-shaped id would be an allowed carrier and would make the sweep assert nothing.

Append to `tests/test_player/test_visibility.py`:

```python
class TestTheAliasHoldsAtTheFarEnd:
    """CAST_PLAYER coalesces the grant's alias; these queries did not."""

    FAR = f"{PREFIX}:e-far"

    def _dusk_elf(self, graph):
        graph.run(
            "MATCH (c:Campaign {slug:$slug}), (s:Entity {id:$strahd}) "
            "CREATE (far:Entity:NPC {id:$far, plane:'canon', name:'Rahadin'}) "
            "CREATE (far)-[:SERVES {status:'accepted'}]->(s)",
            {"slug": SLUG, "strahd": STRAHD, "far": self.FAR}).consume()
        _reveal(graph, STRAHD)
        _reveal(graph, self.FAR, as_name="The Dusk Elf")

    def test_a_neighbours_connections_use_the_alias(self, graph):
        """Channel 3: Strahd's own dossier named Rahadin in rendered text."""
        self._dusk_elf(graph)
        card = _card(graph, "ana")
        others = {c["other"] for c in card["connections"]}
        assert "The Dusk Elf" in others
        assert "Rahadin" not in str(card), (
            "the true name is in a name field of the neighbour's card")

    def test_a_sections_mentions_use_the_alias(self, graph):
        """Channel 4, the mention half: `name` is a name field and takes the
        alias. `surface` exists to match the printed prose and is out of
        scope where a real surface was recorded -- but its last-resort
        fallback must fall back to the ALIASED name, not the true one."""
        self._dusk_elf(graph)
        graph.run(
            "MATCH (far:Entity {id:$far}), (sec:Section {id:$sec}) "
            "CREATE (m:Mention {id:$m})-[:REFERS_TO]->(far) "
            "CREATE (m)-[:IN_SECTION]->(sec)",
            {"far": self.FAR, "sec": KNOWN, "m": f"{self.FAR}@{KNOWN}"},
        ).consume()
        _reveal(graph, KNOWN)
        row = graph.execute_read(lambda tx: visibility.section_for(
            tx, slug=SLUG, reader="ana", section_id=KNOWN,
            dm_query="RETURN 1", dm_params={}))
        named = [m for m in row["mentions"] if m["entity_id"] == self.FAR]
        assert named and named[0]["name"] == "The Dusk Elf"
        assert named[0]["surface"] == "The Dusk Elf"

    def test_a_sections_connections_use_the_alias_at_both_ends(self, graph):
        self._dusk_elf(graph)
        for eid in (STRAHD, self.FAR):
            graph.run(
                "MATCH (e:Entity {id:$e}), (sec:Section {id:$sec}) "
                "MERGE (m:Mention {id:$m})-[:REFERS_TO]->(e) "
                "MERGE (m)-[:IN_SECTION]->(sec)",
                {"e": eid, "sec": KNOWN, "m": f"{eid}@{KNOWN}"}).consume()
        _reveal(graph, KNOWN)
        row = graph.execute_read(lambda tx: visibility.section_for(
            tx, slug=SLUG, reader="ana", section_id=KNOWN,
            dm_query="RETURN 1", dm_params={}))
        assert "Rahadin" not in str(row["connections"])
```

Append to `tests/test_player/test_gated_routes.py`:

```python
class TestTheAtlasUsesTheAlias:
    def test_a_place_revealed_under_an_alias_maps_under_it(self, table):
        """Channel 7: MAPS_PLAYER returned `place.name` raw."""
        with neo4j_session() as s:
            s.run(
                "MATCH (c:Campaign {slug:$slug}) "
                "CREATE (p:Entity:LOCATION {id:$p, plane:'canon', "
                "  name:'Van Richtens Tower'}) "
                "CREATE (m:Map {id:$m, campaign:$slug, name:'tower map'}) "
                "CREATE (m)-[:MAP_OF]->(p)",
                {"slug": SLUG, "p": f"{PREFIX}:e-tower",
                 "m": f"{PREFIX}:map-1"}).consume()
        _as(DM_TOKEN).post("/api/table/reveal", json={
            "campaign": SLUG, "target": f"{PREFIX}:e-tower",
            "as_name": "the ruined tower"})
        got = _as(PLAYER_TOKEN).get(
            "/api/table/maps", params={"campaign": SLUG})
        rows = got.json()["maps"]
        assert rows and rows[0]["place"] == "the ruined tower"
        assert "Van Richten" not in got.text
```

Append to `tests/test_campaign/test_inventory.py` (it already imports `inventory` and `neo4j_session`-adjacent helpers — add whichever of `pytest`, `neo4j_session`, `from backend.player import reader as visibility` are missing, sorted):

```python
class TestPocketsHonourTheAlias:
    PREFIX = "pytest-invalias"
    SLUG = f"{PREFIX}-camp"
    AMULET = f"{PREFIX}:e-amulet"
    HOLDER = f"{PREFIX}:e-holder"

    @pytest.fixture
    def pockets(self):
        with neo4j_session() as session:
            def clean(s):
                s.run("MATCH (n) WHERE n.campaign = $c DETACH DELETE n",
                      {"c": self.SLUG}).consume()
                s.run("MATCH (n) WHERE n.id STARTS WITH $p DETACH DELETE n",
                      {"p": self.PREFIX}).consume()
                s.run("MATCH (c:Campaign {slug:$c}) DETACH DELETE c",
                      {"c": self.SLUG}).consume()

            clean(session)
            session.run(
                "CREATE (:Campaign {slug:$slug, campaign:$slug, name:'P'}) "
                "CREATE (:Entity:ITEM {id:$item, plane:'canon', "
                "  name:'Holy Symbol of Ravenkind'}) "
                "CREATE (:Entity:NPC {id:$npc, plane:'canon', name:'Rahadin'})",
                {"slug": self.SLUG, "item": self.AMULET, "npc": self.HOLDER},
            ).consume()
            yield session
            clean(session)

    def test_the_party_ledger_shows_the_name_the_table_learned(self, pockets):
        """Channel 9: PARTY_LEDGER returned `item.name` raw."""
        pockets.execute_write(lambda tx: visibility.reveal(
            tx, slug=self.SLUG, target=self.AMULET,
            as_name="a strange amulet"))
        pockets.execute_write(lambda tx: inventory.give(
            tx, slug=self.SLUG, item=self.AMULET,
            holder=inventory.party_id(self.SLUG)))
        rows = pockets.execute_read(lambda tx: inventory.party_ledger(
            tx, slug=self.SLUG))
        assert rows and rows[0]["name"] == "a strange amulet"
        assert "Ravenkind" not in str(rows)

    def test_provenance_names_holders_as_the_table_met_them(self, pockets):
        """Channel 8: PROVENANCE_PLAYER returned `holder.name` raw."""
        pockets.execute_write(lambda tx: visibility.reveal(
            tx, slug=self.SLUG, target=self.HOLDER, as_name="The Dusk Elf"))
        pockets.execute_write(lambda tx: inventory.give(
            tx, slug=self.SLUG, item=self.AMULET, holder=self.HOLDER,
            at_session="s2"))
        pockets.execute_write(lambda tx: inventory.give(
            tx, slug=self.SLUG, item=self.AMULET,
            holder=inventory.party_id(self.SLUG), at_session="s4"))
        rows = pockets.execute_read(lambda tx: inventory.provenance_player(
            tx, slug=self.SLUG, item=self.AMULET))
        holders = {r["holder"] for r in rows}
        assert "The Dusk Elf" in holders
        assert "Rahadin" not in str(rows)
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_player/test_visibility.py::TestTheAliasHoldsAtTheFarEnd tests/test_player/test_gated_routes.py::TestTheAtlasUsesTheAlias tests/test_campaign/test_inventory.py::TestPocketsHonourTheAlias -q`
Expected: FAIL — "Rahadin" / "Van Richten" / "Ravenkind" in the payloads.

- [ ] **Step 3: Edit the five queries**

**`backend/player/reader.py`, `ENTITY_PLAYER`** — replace the two connection comprehensions' `other:` entries (the `[...][0]` pattern-comprehension idiom is the one `SEARCH_PLAYER` in table.py already uses to reach a grant from inside an expression):

```
       [(e)-[r]->(far:Entity)
         WHERE NOT type(r) IN $plumbing
           AND ((c)-[:REVEALED]->(far) OR """ + public_clause("far") + """)
         | {dir: 'out', rel: type(r), status: r.status,
            // THE NAME THE TABLE KNOWS THE FAR END BY -- the same coalesce
            // CAST_PLAYER makes. Without it, a revealed neighbour's dossier
            // printed the aliased entity's true name in its Connections rail.
            other: CASE WHEN coalesce(
                     [(c)-[gf:REVEALED]->(far) | gf.as_name][0], '') <> ''
                   THEN [(c)-[gf:REVEALED]->(far) | gf.as_name][0]
                   ELSE far.name END,
            other_id: far.id,
            other_labels: labels(far), other_plane: far.plane}]
       +
       [(e)<-[r]-(near:Entity)
         WHERE NOT type(r) IN $plumbing
           AND ((c)-[:REVEALED]->(near) OR """ + public_clause("near") + """)
         | {dir: 'in', rel: type(r), status: r.status,
            other: CASE WHEN coalesce(
                     [(c)-[gn:REVEALED]->(near) | gn.as_name][0], '') <> ''
                   THEN [(c)-[gn:REVEALED]->(near) | gn.as_name][0]
                   ELSE near.name END,
            other_id: near.id,
            other_labels: labels(near), other_plane: near.plane}]
       AS connections
```

**`backend/player/reader.py`, `SECTION_PLAYER`** — bind the grants with two `OPTIONAL MATCH`es (each `(c, t)` pair has at most one `REVEALED` edge — `GRANT` MERGEs — so cardinality is unchanged and the `DISTINCT` collects stay honest). After the existing `OPTIONAL MATCH (named:Entity)...WHERE...` block add:

```
OPTIONAL MATCH (c)-[gn:REVEALED]->(named)
```

and after the `OPTIONAL MATCH (named)-[edge]->(far:Entity) WHERE ...` block add:

```
OPTIONAL MATCH (c)-[gf:REVEALED]->(far)
```

Then in the RETURN, the mentions collect becomes:

```
       collect(DISTINCT {
         entity_id: named.id,
         name: CASE WHEN coalesce(gn.as_name, '') <> ''
               THEN gn.as_name ELSE named.name END,
         kind: named.kind,
         plane: named.plane,
         // THE PRINTED FORM WINS -- `surface` must match the prose so the
         // reader can underline it, and the prose is conceded under the
         // 2026-09-09 ruling. Only the LAST-RESORT fallback (no recorded
         // surface at all) is aliased: it was never the printed form, just
         // a guess, and the guess must not out the alias.
         surface: coalesce(m.display_name, m.surface,
                           CASE WHEN coalesce(gn.as_name, '') <> ''
                           THEN gn.as_name ELSE named.name END)
       }) AS mentions,
       collect(DISTINCT {
         from: CASE WHEN coalesce(gn.as_name, '') <> ''
               THEN gn.as_name ELSE named.name END,
         from_id: named.id,
         rel: type(edge),
         to: CASE WHEN coalesce(gf.as_name, '') <> ''
             THEN gf.as_name ELSE far.name END,
         to_id: far.id, plane: far.plane, status: edge.status
       }) AS connections
```

**`backend/api/routes/table.py`, `MAPS_PLAYER`** — bind the grant in the pattern and coalesce:

```
MAPS_PLAYER = """
MATCH (c:Campaign {slug:$slug})-[g:REVEALED]->(place:Entity)<-[:MAP_OF]-(m:Map)
WHERE m.campaign = $slug
OPTIONAL MATCH (m)-[:IMAGE]->(a:Asset)
RETURN m.id AS id, m.name AS name, place.id AS place_id,
       CASE WHEN coalesce(g.as_name, '') <> '' THEN g.as_name
            ELSE place.name END AS place,
       a.id AS asset_id, a.origin AS origin
ORDER BY m.name
"""
```

(`m.name` is DM-typed free prose — channel 12, NARROWS — and stays; the DM names their own maps for their table.)

**`backend/campaign/inventory.py`, `PROVENANCE_PLAYER`** — add one `OPTIONAL MATCH` and the coalesce (both existing gates untouched):

```
PROVENANCE_PLAYER = """
MATCH (c:Campaign {slug:$slug}), (item:Entity {id:$item})
WHERE (c)-[:REVEALED]->(item)
   OR EXISTS {
     MATCH (:Entity {id:$party})-[:HOLDS {campaign:$slug}]->(item)
   }
MATCH (holder:Entity)-[h:HOLDS {campaign:$slug}]->(item)
WHERE holder.id = $party OR (c)-[:REVEALED]->(holder)
OPTIONAL MATCH (c)-[gh:REVEALED]->(holder)
RETURN holder.id AS holder_id,
       CASE WHEN coalesce(gh.as_name, '') <> '' THEN gh.as_name
            ELSE holder.name END AS holder,
       h.since_session AS since_session, h.until_session AS until_session
ORDER BY h.since_session, holder.name
"""
```

**`backend/campaign/inventory.py`, `PARTY_LEDGER`** — the query never bound the campaign node; bind it, join the item's grant, coalesce, and order by the shown name:

```
PARTY_LEDGER = """
MATCH (c:Campaign {slug:$slug})
MATCH (holder:Entity {id:$party})-[h:HOLDS {campaign:$slug}]->(item:Entity)
WHERE h.until_session IS NULL
OPTIONAL MATCH (c)-[gi:REVEALED]->(item)
RETURN holder.id AS holder_id, holder.name AS holder,
       item.id AS item_id,
       CASE WHEN coalesce(gi.as_name, '') <> '' THEN gi.as_name
            ELSE item.name END AS name,
       item.plane AS plane,
       h.since_session AS since_session, coalesce(h.note, '') AS note
ORDER BY name
"""
```

Extend each query's `#:` comment with one line naming the coalesce and pointing at `CAST_PLAYER` as the idiom (e.g. for `PARTY_LEDGER`: an item handed to the party under an alias — or before ever being revealed — showed its true `item.name`; the grant's `as_name` now wins, the same ruling `CAST_PLAYER` makes; an item with NO grant has no alias to honour and keeps its name, which is the DM's own act of handing it over).

- [ ] **Step 4: Run the new tests, then both full suites (sequentially)**

Run: `.venv/bin/python -m pytest tests/test_player/ tests/test_campaign/test_inventory.py tests/test_api/ -q` — expected: PASS.
Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass.
Then: `cd web && npm test` — expected: PASS (payload fields did not change names or types).

- [ ] **Step 5: Ruff and commit**

```bash
.venv/bin/python -m ruff check backend/player/reader.py backend/api/routes/table.py \
  backend/campaign/inventory.py tests/test_player/test_visibility.py \
  tests/test_player/test_gated_routes.py tests/test_campaign/test_inventory.py
git add backend/player/reader.py backend/api/routes/table.py backend/campaign/inventory.py \
  tests/test_player/test_visibility.py tests/test_player/test_gated_routes.py \
  tests/test_campaign/test_inventory.py
git commit -m "fix: the alias holds at the far end -- five missed as_name coalesces"
```

---

### Task 8: The read tripwire, and the alias `xfail` resolved under the ruling

Two closures. First, a CI sibling to the write sweep: every route handler must be ABLE to ask who is calling (take a `Request`), or be named on an allow-list with a reason — so the next Request-less route fails CI the day it is added. Second, `tests/test_api/test_rooms.py:163` holds a strict `xfail` (`test_the_cast_carries_no_trace_of_the_true_name`) asserting the true name appears NOWHERE in a cast row with a canon-shaped id. Under the 2026-09-09 ruling that is the secrecy we are declining — the id may carry the slug — so the xfail is replaced by a passing test of what IS guaranteed, and the ruling is written down in `reader.py` where the escalation currently says "unanswered".

(Note: the write sweep lives in `tests/test_api/test_campaign_ownership.py` as `TestEveryWriteRouteIsGuarded` — an AST sweep over the route files — not in `test_auth.py`, whose enumeration is the 401 sweep. The read sibling goes beside the write sweep and uses its idiom, because "takes a Request parameter" is a fact about source, not about the routing table.)

**Files:**
- Modify: `tests/test_api/test_campaign_ownership.py` — generalise `_handlers`, add the read sweep class
- Modify: `tests/test_api/test_rooms.py` — replace the xfail (~lines 163-199)
- Modify: `backend/player/reader.py` — the `CAST_PLAYER` comment block (the "escalated to the owner and unanswered" sentence, ~lines 197-210)
- Test: the new tests are the deliverable

**Interfaces:**
- Consumes: every route change from Tasks 1–6 (the sweep passes only because those handlers now take `Request`).

- [ ] **Step 1: Generalise `_handlers` and write the read sweep (it should PASS immediately — the tripwire's failing state is the future route it exists to catch; verify it by test-mutating in step 3)**

In `tests/test_api/test_campaign_ownership.py`, change `_handlers` to take the file list:

```python
def _handlers(paths: tuple[Path, ...] = ROUTES) -> list[tuple[ast.FunctionDef, set]]:
    """Every route function in the modules, with its HTTP verbs."""
    found = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            verbs = {
                d.func.attr
                for d in node.decorator_list
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
            }
            if verbs:
                found.append((node, verbs))
    return found
```

(the existing call sites use `_handlers()` and are untouched). Then append:

```python
#: Every router with an HTTP surface, for the READ sweep. Wider than `ROUTES`:
#: the write sweep has no business in `access.py` (its routes are open by
#: design and would all "fail" it), but the read sweep's question -- CAN this
#: handler ask who is calling -- is asked of every route the app serves.
ALL_ROUTE_FILES: tuple[Path, ...] = (
    Path("backend/api/routes/access.py"),
    Path("backend/api/routes/lab.py"),
    *ROUTES,
)

#: Handlers that take no `Request` ON PURPOSE. Every entry needs a reason a
#: reviewer can reject; a name here without one is a hole. THE LIST IS THE
#: DECISION RECORD -- deleting a route must delete its row (enforced below),
#: and adding a Request-less route means arguing a new row past review.
UNGATED_BY_DESIGN: dict[str, str] = {
    "login": (
        "open by design, outside /api: how a returning player gets a token "
        "back. Gated, nobody with an account could ever sign in again. "
        "Returns no book text; one 401 message avoids account enumeration."),
    "read_invite": (
        "open by design, outside /api: an invited stranger holds no "
        "credential yet and must be told whose game they were asked to "
        "join. Needs a DM-minted code; returns campaign name and inviter "
        "only."),
    "accept_invite": (
        "open by design, outside /api: consumes a single-use DM-minted "
        "code and CREATES the credential it would otherwise demand."),
    "config": (
        "model list, prices, loaded-book titles and chapter counts, seed "
        "example subjects. Mild deployment metadata; no campaign material "
        "and no answer that differs by reader."),
    "read_log": (
        "safe by construction: it reports grants, and a grant IS the "
        "permission -- there is nothing in it a reader was not already "
        "allowed to see. The as_name coalesce is in the LOG query itself."),
    "list_books": (
        "book slugs, titles and chapter counts -- the shelf, not the "
        "prose. The picker needs it before a campaign exists."),
    "read_asset": (
        "bytes behind a content-addressed id (sha256, 256 bits): "
        "unguessable while nothing ungated hands ids out, which the "
        "/portraits gate now guarantees. Gating it would also break the "
        "immutable-cache contract player browsers already hold."),
}


class TestEveryRouteKnowsItsCaller:
    """The read sibling of the write sweep above: a route that takes no
    `Request` CANNOT ask who is calling and serves everyone the DM-shaped
    payload. Fourteen of those became the player-boundary audit; this makes
    the fifteenth a red test on the day it is written."""

    def test_there_are_routes_to_check(self):
        assert len(_handlers(ALL_ROUTE_FILES)) > 30

    def test_every_route_can_ask_who_is_calling(self):
        missing = []
        for node, _verbs in _handlers(ALL_ROUTE_FILES):
            if node.name in UNGATED_BY_DESIGN:
                continue
            annotations = {
                a.annotation.id
                for a in [*node.args.args, *node.args.kwonlyargs]
                if isinstance(a.annotation, ast.Name)
            }
            if "Request" not in annotations:
                missing.append(node.name)
        assert not missing, (
            "routes that cannot ask who is calling (take no Request) and are "
            f"not argued onto UNGATED_BY_DESIGN: {missing}")

    def test_the_allowlist_names_only_routes_that_exist(self):
        """A stale entry would silently exempt the next function to take
        its name -- the same discipline READ_ONLY_POSTS keeps."""
        names = {node.name for node, _ in _handlers(ALL_ROUTE_FILES)}
        assert set(UNGATED_BY_DESIGN) <= names, (
            set(UNGATED_BY_DESIGN) - names)

    def test_every_exemption_states_its_reason(self):
        for name, reason in UNGATED_BY_DESIGN.items():
            assert len(reason.split()) >= 8, (
                f"{name}: an allow-list entry without an argued reason "
                "is a hole")
```

- [ ] **Step 2: Run it**

Run: `.venv/bin/python -m pytest tests/test_api/test_campaign_ownership.py -q`
Expected: PASS. If `test_every_route_can_ask_who_is_calling` fails, a route from Tasks 1–6 was missed — fix THAT task's route, not this list.

- [ ] **Step 3: Prove the tripwire trips**

Temporarily delete `http: Request,` from `read_settings` in `backend/api/routes/table.py`, run `.venv/bin/python -m pytest tests/test_api/test_campaign_ownership.py::TestEveryRouteKnowsItsCaller -q`, confirm it FAILS naming `read_settings`, then `git checkout backend/api/routes/table.py` to restore.

- [ ] **Step 4: Replace the xfail in `tests/test_api/test_rooms.py`**

Delete the `@pytest.mark.xfail(...)` decorator and the whole `test_the_cast_carries_no_trace_of_the_true_name` function (~lines 163-199). In their place:

```python
@pytest.mark.neo4j
def test_an_aliased_canon_shaped_id_still_shows_the_alias_as_the_name(table):
    """THE RULING (2026-09-09): an alias is a display convenience, not a
    secret. Canon ids are minted from names, the players own the book, and a
    player reading `cos:strahd-von-zarovich` out of a URL is not a threat
    this product defends against. What IS guaranteed -- and what this test
    holds -- is that every field the product renders as a NAME carries the
    name the table learned. The strict xfail that stood here asserted the
    stronger claim ("no trace of the true name anywhere in the payload"),
    which is exactly the secrecy the ruling declines: it is gone, and this
    is the regression test for the guarantee we actually make, on an id
    shaped the way real ones are.
    """
    with neo4j_session() as s:
        s.run(
            "MATCH (c:Campaign {slug:$slug}) "
            "CREATE (e:Entity {id:'pytest-cos:strahd-von-zarovich', "
            "                  name:'Strahd von Zarovich', kind:'npc'}) "
            "CREATE (c)-[:REVEALED {as_name:'the coachman'}]->(e)",
            {"slug": SLUG},
        )
        found = reader.cast_for(s, slug=SLUG, reader="somebody")
    row = next(r for r in found
               if r["id"] == "pytest-cos:strahd-von-zarovich")
    assert row["name"] == "the coachman"
    assert row["as_name"] == "the coachman"
    assert "strahd" not in row["name"].lower()
```

Also update the two comments that point at the xfail: `tests/test_api/test_rooms.py:30` ("The `xfail` below needs an id minted from a name…") and `:127` ("The `xfail` below makes that sweeping claim…") — rewrite each to point at the replacement test and the ruling instead.

- [ ] **Step 5: Write the ruling into `backend/player/reader.py`**

In the `CAST_PLAYER` comment block, replace the sentence ending item 1 — "A surrogate id would change the contract for `/e/{id}`, `entity_for`, `reveal` and `conceal` all at once, so it is escalated to the owner and unanswered -- see the `xfail` in `tests/test_api/test_rooms.py` that becomes the regression test the day it is answered." — with:

```
#:      RULED, 2026-09-09: an alias is a display convenience, not a secret.
#:      The id may carry the slug -- the players own the book, and a
#:      surrogate-handle layer was priced and declined. The guarantee is
#:      narrower and real: every field rendered as a NAME carries the name
#:      the table learned. `tests/test_api/test_rooms.py` holds it.
```

- [ ] **Step 6: Full suites, sequentially**

Run: `.venv/bin/python -m pytest tests/ -q` — expected: all pass, none xfailed on the alias question.
Then: `cd web && npm test` — expected: PASS.

- [ ] **Step 7: Ruff and commit**

```bash
.venv/bin/python -m ruff check tests/test_api/test_campaign_ownership.py \
  tests/test_api/test_rooms.py backend/player/reader.py
git add tests/test_api/test_campaign_ownership.py tests/test_api/test_rooms.py \
  backend/player/reader.py
git commit -m "test: every route must know its caller, and the alias ruling is written down"
```

---

## Self-review checklist (run after Task 8)

1. **Audit coverage:** fixes 1–12 of `player-boundary.md` → Tasks 1 (fix 1), 2 (fixes 2, 3, 8), 3 (fixes 4, 10, 11), 4 (fixes 5, 7, 12), 5 (fix 6), 6 (fix 9). Alias channels 3/4-half/7/8/9 → Task 7; channel 1 → Task 2; channel 10 → Task 2; channel 11 → Task 4; channel 14 → Task 6. Channels 2, 5, 6, 12, 13 and the prose half of 4 are conceded under the ruling — deliberately unplanned.
2. **DM regression sweep:** every reshaped route has a DM-path test; ChatPane's `campaign: null` mode is tested at the gate in Task 1; the open deployment is tested in Tasks 1–3 and inherited by every `dm_only`/`audience` caller.
3. **Both suites green, run sequentially, never concurrently.**
