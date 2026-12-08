"""Accounts, invites, and the gate they sit behind."""

import pytest
from fastapi.testclient import TestClient

from backend.api import accounts, auth
from backend.api.main import app
from backend.campaign import identity
from backend.core.config import settings
from backend.core.database import neo4j_session

PASSWORD = "a very long passphrase"


@pytest.fixture
def clean_accounts():
    """Accounts are global, not campaign-scoped, so each test clears its own."""
    with neo4j_session() as session:
        session.run("MATCH (a:Account) WHERE a.email STARTS WITH 'test-' DETACH DELETE a").consume()
    yield
    with neo4j_session() as session:
        session.run("MATCH (a:Account) WHERE a.email STARTS WITH 'test-' DETACH DELETE a").consume()


@pytest.mark.neo4j
def test_a_new_account_gets_a_token_that_identifies_it(clean_accounts):
    with neo4j_session() as session:
        token = identity.create_account(session, email="test-a@example.com", password=PASSWORD)
        assert token.startswith("tbl-")
        who = identity.who_holds(session, token_fp=auth.fingerprint(token))
    assert who == "test-a@example.com"


@pytest.mark.neo4j
def test_the_same_email_cannot_be_registered_twice(clean_accounts):
    with neo4j_session() as session:
        identity.create_account(session, email="test-b@example.com", password=PASSWORD)
        with pytest.raises(identity.EmailTaken):
            identity.create_account(session, email="test-b@example.com", password=PASSWORD)


@pytest.mark.neo4j
def test_email_is_matched_without_case(clean_accounts):
    with neo4j_session() as session:
        identity.create_account(session, email="Test-C@Example.COM", password=PASSWORD)
        token = identity.authenticate(session, email="test-c@example.com", password=PASSWORD)
    assert token


@pytest.mark.neo4j
def test_a_wrong_password_authenticates_to_nothing(clean_accounts):
    with neo4j_session() as session:
        identity.create_account(session, email="test-d@example.com", password=PASSWORD)
        assert identity.authenticate(session, email="test-d@example.com", password="wrong") == ""


@pytest.mark.neo4j
def test_an_unknown_email_authenticates_to_nothing(clean_accounts):
    with neo4j_session() as session:
        nobody = identity.authenticate(
            session, email="test-nobody@example.com", password=PASSWORD
        )
        assert nobody == ""


@pytest.mark.neo4j
def test_an_unknown_email_still_pays_for_a_password_check(clean_accounts, monkeypatch):
    # No short-circuit on a missing row: skipping the hash comparison here
    # would make "no such account" answer faster than "wrong password for a
    # real one," which is an enumeration oracle by timing alone.
    calls = []
    real_verify = accounts.verify_password

    def spy(password, stored):
        calls.append((password, stored))
        return real_verify(password, stored)

    monkeypatch.setattr(accounts, "verify_password", spy)
    with neo4j_session() as session:
        identity.authenticate(session, email="test-nobody@example.com", password=PASSWORD)
    assert len(calls) == 1
    assert calls[0][0] == PASSWORD


@pytest.mark.neo4j
def test_logging_in_again_replaces_the_old_token(clean_accounts):
    # One live credential per account: a password change or a fresh login must
    # not leave a previous browser holding a working key.
    with neo4j_session() as session:
        first = identity.create_account(session, email="test-e@example.com", password=PASSWORD)
        second = identity.authenticate(session, email="test-e@example.com", password=PASSWORD)
        assert first != second
        assert identity.who_holds(session, token_fp=auth.fingerprint(first)) == ""
        holder = identity.who_holds(session, token_fp=auth.fingerprint(second))
        assert holder == "test-e@example.com"


@pytest.mark.neo4j
def test_an_account_alone_closes_the_gate(clean_accounts, monkeypatch):
    # The failure this prevents: accounts configured, ACCESS_TOKENS unset, and
    # every route answering anyone because readers() is empty.
    monkeypatch.setattr(settings, "access_tokens", "")
    with neo4j_session() as session:
        identity.create_account(session, email="test-f@example.com", password=PASSWORD)
    auth.note_account_created()
    assert auth.gated()

    client = TestClient(app)
    assert client.get("/api/table/books").status_code == 401


@pytest.mark.neo4j
def test_an_account_token_is_accepted_like_a_dm_key(clean_accounts, monkeypatch):
    monkeypatch.setattr(settings, "access_tokens", "")
    with neo4j_session() as session:
        token = identity.create_account(session, email="test-g@example.com", password=PASSWORD)
    auth.note_account_created()

    client = TestClient(app)
    ok = client.get("/api/table/books", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200


def test_with_neither_kind_configured_the_gate_stays_open(monkeypatch):
    # Local development and the rest of the suite depend on this.
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    assert not auth.gated()


def test_an_accounts_flag_alone_closes_the_gate_without_a_real_account(monkeypatch):
    # `test_an_account_alone_closes_the_gate` above proves this end to end,
    # but it is neo4j-marked and therefore deselected from the default
    # `-m "not neo4j"` run. The rule it pins -- accounts alone close the
    # gate -- has to be checked on every run, not only when Neo4j happens to
    # be up, so this asserts it with the flag set by hand and no graph at all.
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", True)
    client = TestClient(app)
    assert client.get("/api/table/books").status_code == 401


def test_a_failed_priming_attempt_leaves_the_cache_alone(monkeypatch):
    # `prime_account_cache` leaving `_ACCOUNTS_EXIST` untouched on failure is
    # only a safe default once something has already set it correctly. On a
    # cache that has never primed, "leave it alone" IS "say no accounts
    # exist" -- which is exactly the bug: pinned directly, no HTTP involved.
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    monkeypatch.setattr(auth, "_PRIMED", False)

    def boom():
        raise RuntimeError("graph is down")

    monkeypatch.setattr("backend.core.database.read_only_session", boom)
    auth.prime_account_cache()
    assert auth._ACCOUNTS_EXIST is False
    assert auth._PRIMED is False
    # AND IT SAYS SO. The flag below is what lets `gated()` tell "asked and
    # could not find out" from "never asked" -- see the two tests after this.
    assert auth._PRIME_FAILED is True


def test_gated_retries_priming_once_the_graph_recovers(monkeypatch):
    # The property this whole fix exists for: a boot that raced Neo4j must
    # close the moment the graph answers, not stay open for the rest of the
    # process. The graph itself is faked throughout, so this runs without
    # `-m neo4j` and lands in the default CI sweep.
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    monkeypatch.setattr(auth, "_PRIMED", False)
    monkeypatch.setattr(auth, "_LAST_PRIME_ATTEMPT", 0.0)

    clock = {"t": 1_000.0}
    monkeypatch.setattr(auth.time, "monotonic", lambda: clock["t"])

    calls = {"n": 0}

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def flaky_read_only_session():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("graph is down")
        return _FakeSession()

    monkeypatch.setattr("backend.core.database.read_only_session", flaky_read_only_session)
    monkeypatch.setattr("backend.campaign.identity.account_count", lambda tx: 1)

    # The graph is down. Priming fails, and a failed attempt CLOSES the gate --
    # "we asked and could not find out" is not "nobody is registered here".
    assert auth.gated()
    assert auth._PRIMED is False
    assert auth._PRIME_FAILED is True
    assert calls["n"] == 1

    # Immediately again: still inside the retry window, so no second attempt
    # is spent on an outage that has not had time to change.
    assert auth.gated()
    assert calls["n"] == 1

    # The graph recovers, and enough time passes for a retry to be due. The
    # answer it gives is that one account exists, so the gate stays shut -- but
    # now for the real reason rather than for want of an answer.
    clock["t"] += auth._PRIME_RETRY_SECONDS + 1
    assert auth.gated()
    assert auth._PRIMED is True
    assert auth._PRIME_FAILED is False
    assert calls["n"] == 2


def test_a_prime_nobody_has_attempted_yet_leaves_the_gate_open(monkeypatch):
    """NEVER ASKED IS NOT THE SAME AS ASKED AND UNANSWERED.

    This is the state a laptop boots into and the state the whole test suite
    runs in -- `TestClient` never runs `lifespan`, so nothing ever primes --
    and it must stay OPEN or every other test in the repository 401s. The
    retry is held off by the rate limiter here, which is exactly the window in
    which `gated()` has to answer from the flags alone.
    """
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    monkeypatch.setattr(auth, "_PRIMED", False)
    monkeypatch.setattr(auth, "_PRIME_FAILED", False)
    monkeypatch.setattr(auth.time, "monotonic", lambda: 1_000.0)
    monkeypatch.setattr(auth, "_LAST_PRIME_ATTEMPT", 1_000.0)
    assert not auth.gated()


def test_a_prime_that_was_attempted_and_failed_closes_the_gate(monkeypatch):
    """ASKED AND UNANSWERED FAILS CLOSED, and this is the finding that
    overturned the earlier ruling here.

    The argument for staying open was that a graph which is down cannot serve
    book prose anyway, so exposure begins only when it recovers -- which is
    when the retry heals it. But the retry fires on a timer, not at the
    instant of recovery, so for up to `_PRIME_RETRY_SECONDS` the graph is UP,
    `gated()` still says no, nobody is identified, and `player.audience` maps
    an empty reader to the DM view. Two published books, widest view, real
    window.
    """
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)
    monkeypatch.setattr(auth, "_PRIMED", False)
    monkeypatch.setattr(auth, "_PRIME_FAILED", False)
    monkeypatch.setattr(auth, "_LAST_PRIME_ATTEMPT", 0.0)

    def boom():
        raise RuntimeError("graph is down")

    monkeypatch.setattr("backend.core.database.read_only_session", boom)

    assert auth.gated()
    assert auth._PRIME_FAILED is True

    client = TestClient(app)
    assert client.get("/api/table/books").status_code == 401


def test_the_retry_runs_even_when_an_env_key_is_configured(monkeypatch):
    """THE HYBRID DEPLOYMENT THIS BRANCH EXISTS FOR.

    The retry used to sit below `if readers(): return True`, so with
    `ACCESS_TOKENS` set it never ran at all: a boot that raced Neo4j left
    `_PRIMED` false for the life of the process, and -- with `identify()`'s
    old `_ACCOUNTS_EXIST` short-circuit -- every player's token was refused
    until somebody restarted the container. `gated()` still answers `True`
    from the environment; what it must not do is skip the repair on the way
    there.
    """
    monkeypatch.setattr(settings, "access_tokens", f"alice:{auth.fingerprint('k')}")
    monkeypatch.setattr(auth, "_PRIMED", False)
    monkeypatch.setattr(auth, "_PRIME_FAILED", False)
    monkeypatch.setattr(auth, "_LAST_PRIME_ATTEMPT", 0.0)
    monkeypatch.setattr(auth.time, "monotonic", lambda: 1_000.0)

    tries = {"n": 0}

    def counted():
        tries["n"] += 1

    monkeypatch.setattr(auth, "prime_account_cache", counted)
    assert auth.gated()
    assert tries["n"] == 1


def test_an_account_token_is_checked_even_when_the_cache_says_no_accounts(monkeypatch):
    """`identify()` NO LONGER SHORT-CIRCUITS ON `_ACCOUNTS_EXIST`.

    The cache reads `False` both when there genuinely are no accounts and when
    priming never succeeded, so that short-circuit turned one lost boot race
    into "every account token is refused, forever". The graph is faked here,
    so the assertion is simply that the lookup HAPPENS.
    """
    monkeypatch.setattr(settings, "access_tokens", "")
    monkeypatch.setattr(auth, "_ACCOUNTS_EXIST", False)

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("backend.core.database.read_only_session", _FakeSession)
    monkeypatch.setattr(
        "backend.campaign.identity.who_holds", lambda tx, **kw: "sam@example.com"
    )
    assert auth.identify("tbl-whatever") == "sam@example.com"


def test_a_graph_failure_refuses_a_token_rather_than_raising(monkeypatch):
    """FAIL CLOSED, AND AS A 401 RATHER THAN A 500. `identify` reaches the
    graph on any token the environment did not recognise, so a database blip
    would otherwise put a driver exception through a security check on every
    request -- and tell a stranger more about the deployment than a refusal
    does."""
    monkeypatch.setattr(settings, "access_tokens", f"alice:{auth.fingerprint('k')}")

    def boom():
        raise RuntimeError("graph is down")

    monkeypatch.setattr("backend.core.database.read_only_session", boom)
    assert auth.identify("tbl-not-checkable") == ""
    # The DM's key still works: it never reaches the graph at all.
    assert auth.identify("k") == "alice"


def test_there_is_no_self_service_registration_route(monkeypatch):
    """THE TRIPWIRE ON A DELETED ROUTE.

    `/auth/register` was in `OPEN_PATHS`, so it answered on a GATED
    deployment: a stranger POSTed an email and a password, got a `tbl-` token,
    `note_account_created` closed the gate behind them, `identify` then
    honoured the token they had just minted, and `ReaderGate` let them through
    to routes that return the prose of two published books. Accounts are made
    in one place now -- `/invite/{code}/accept`, which needs a code the DM
    issued by hand -- and this fails if anybody restores the shortcut without
    meaning to.
    """
    monkeypatch.setattr(settings, "access_tokens", "")
    client = TestClient(app)
    gone = client.post(
        "/auth/register", json={"email": "test-x@example.com", "password": PASSWORD}
    )
    assert gone.status_code == 404
    assert "/auth/register" not in app.openapi().get("paths", {})
    assert "/auth/register" not in auth.OPEN_PATHS


@pytest.mark.neo4j
def test_accepting_an_invite_then_logging_in_returns_usable_tokens(
    clean_accounts, invite_table, monkeypatch
):
    # THROUGH THE INVITE, because that is now the only way an account is made.
    # What is under test is unchanged: the token an account is created with
    # opens `/api`, and signing in again returns a different working one.
    monkeypatch.setattr(settings, "access_tokens", "")
    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)

    made = client.post(
        f"/invite/{code}/accept", json={"email": "test-h@example.com", "password": PASSWORD}
    )
    assert made.status_code == 200
    token = made.json()["token"]
    opened = client.get("/api/table/books", headers={"Authorization": f"Bearer {token}"})
    assert opened.status_code == 200

    again = client.post("/auth/login", json={"email": "test-h@example.com", "password": PASSWORD})
    assert again.status_code == 200
    assert again.json()["token"] != token


@pytest.mark.neo4j
def test_a_taken_email_is_refused_with_a_409_that_says_to_sign_in(
    clean_accounts, invite_table
):
    # A RETURNING PLAYER CLICKING A NEW INVITE LINK. The 409 used to read
    # "that email is already registered" -- the same words registration used
    # -- so a frontend had no way to tell "you already have an account, sign
    # in" from any other conflict. The status code is the same; the message is
    # the part a UI can route on.
    with neo4j_session() as session:
        first_code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
        second_code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)

    made = client.post(
        f"/invite/{first_code}/accept",
        json={"email": "test-i@example.com", "password": PASSWORD},
    )
    assert made.status_code == 200
    again = client.post(
        f"/invite/{second_code}/accept",
        json={"email": "test-i@example.com", "password": PASSWORD},
    )
    assert again.status_code == 409
    assert "sign in" in again.json()["detail"]


@pytest.mark.neo4j
def test_a_bad_login_is_401_and_says_nothing_about_which_half_was_wrong(
    clean_accounts, invite_table
):
    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)
    client.post(
        f"/invite/{code}/accept", json={"email": "test-j@example.com", "password": PASSWORD}
    )
    wrong_pw = client.post("/auth/login", json={"email": "test-j@example.com", "password": "nope"})
    no_such = client.post("/auth/login", json={"email": "test-k@example.com", "password": PASSWORD})
    assert wrong_pw.status_code == no_such.status_code == 401
    # An enumeration oracle would let a stranger learn who has an account here.
    assert wrong_pw.json()["detail"] == no_such.json()["detail"]


def test_a_short_password_is_refused(monkeypatch):
    # NO GRAPH AND NO REAL CODE NEEDED: the length rule lives on the request
    # model, so a 422 is decided before the handler opens a session. That is
    # what keeps this in the default `-m "not neo4j"` sweep.
    monkeypatch.setattr(settings, "access_tokens", "")
    client = TestClient(app)
    r = client.post(
        "/invite/any-code-at-all/accept",
        json={"email": "test-l@example.com", "password": "short"},
    )
    assert r.status_code == 422


#: A real table to mint invites against, seeded and torn down by
#: `invite_table` below -- NOT `p13-home`. CI's Neo4j is a fresh service
#: container with no campaigns in it at all (`.github/workflows/ci.yml`
#: starts `neo4j:5-community` from empty), so minting against a table that
#: only happens to exist on a laptop that already has a game in it meant
#: these three tests skipped in CI forever, silently, running the security
#: properties this task exists for nowhere at all.
INVITE_CAMPAIGN = "test-invite-table"


def _wipe_invite_debris(session, slug: str) -> None:
    # `:Invite` AND `:InviteClaim` (see `identity.CLAIM_INVITE`) carry no
    # `campaign` property for `check_invariants`' orphan sweep to catch, and
    # a seated `:Player` is keyed on `(reader, campaign)` rather than owned by
    # the campaign node itself -- none of `clean_accounts` (which only knows
    # `:Account`) touches any of these, so this test file has to.
    session.run(
        "MATCH (i:Invite)-[:TO]->(:Campaign {slug:$s}) "
        "OPTIONAL MATCH (claim:InviteClaim {code: i.code}) "
        "DETACH DELETE i, claim",
        {"s": slug},
    ).consume()
    session.run("MATCH (p:Player {campaign:$s}) DETACH DELETE p", {"s": slug}).consume()
    session.run("MATCH (c:Campaign {slug:$s}) DETACH DELETE c", {"s": slug}).consume()


@pytest.fixture
def invite_table():
    """A real, disposable campaign -- so `mint_invite` has something to
    MATCH in every environment this suite runs in, CI included."""
    with neo4j_session() as session:
        _wipe_invite_debris(session, INVITE_CAMPAIGN)
        session.run(
            "CREATE (:Campaign {slug:$s, name:'Invite Test Table', plane:'campaign'})",
            {"s": INVITE_CAMPAIGN},
        ).consume()
    yield INVITE_CAMPAIGN
    with neo4j_session() as session:
        _wipe_invite_debris(session, INVITE_CAMPAIGN)


def _mint_or_skip(session, *, slug: str, inviter: str) -> str:
    # BELT AND BRACES, NOT THE PRIMARY DEFENCE: `invite_table` guarantees the
    # campaign exists, so this should never actually skip. It stays as a
    # tripwire for a database that somehow doesn't have it, and the `except`
    # is narrowed to `mint_invite`'s OWN missing-campaign message rather than
    # bare `ValueError`, so a genuine future bug in `mint_invite` that also
    # happens to raise `ValueError` fails loudly instead of reading as
    # "campaign not found" and vanishing into a skip.
    try:
        return identity.mint_invite(session, slug=slug, inviter=inviter)
    except ValueError as bad:
        if f"no campaign {slug!r}" not in str(bad):
            raise
        pytest.skip(f"campaign {slug!r} is not in this database")


@pytest.mark.neo4j
def test_an_invite_names_the_table_and_no_book(clean_accounts, invite_table):
    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)

    # Readable with NO credential at all -- that is the whole point.
    seen = client.get(f"/invite/{code}")
    assert seen.status_code == 200
    body = seen.json()
    assert body["inviter"] == "Chris"
    assert body["campaign"] == invite_table
    # Nothing else. A leaked code must not be a reading licence.
    assert set(body) == {"campaign", "campaign_name", "inviter"}


@pytest.mark.neo4j
def test_an_unknown_code_is_404_not_500(clean_accounts):
    client = TestClient(app)
    assert client.get("/invite/not-a-real-code").status_code == 404


@pytest.mark.neo4j
def test_accepting_an_invite_creates_an_account_and_seats_it(clean_accounts, invite_table):
    from backend.campaign import roles

    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)

    taken = client.post(
        f"/invite/{code}/accept",
        json={"email": "test-m@example.com", "password": PASSWORD},
    )
    assert taken.status_code == 200
    token = taken.json()["token"]

    with neo4j_session() as session:
        assert roles.role_of(session, slug=invite_table, reader="test-m@example.com") == "player"
    assert client.get(
        "/api/table/books", headers={"Authorization": f"Bearer {token}"}
    ).status_code == 200


@pytest.mark.neo4j
def test_a_code_is_spent_once(clean_accounts, invite_table):
    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)
    first = client.post(
        f"/invite/{code}/accept", json={"email": "test-n@example.com", "password": PASSWORD}
    )
    second = client.post(
        f"/invite/{code}/accept", json={"email": "test-o@example.com", "password": PASSWORD}
    )
    assert first.status_code == 200
    assert second.status_code == 410


@pytest.mark.neo4j
def test_account_count_counts_the_accounts_that_exist(clean_accounts):
    """THE FUNCTION THAT DECIDES WHETHER A DEPLOYMENT IS OPEN, and until now
    its Cypher ran nowhere: `prime_account_cache` is the only caller and every
    test of the gate set `_ACCOUNTS_EXIST` by hand. A typo in `COUNT` would
    have read as "no accounts" -- which is the open answer."""
    with neo4j_session() as session:
        before = identity.account_count(session)
        identity.create_account(session, email="test-count@example.com", password=PASSWORD)
        # NOT `== 1`: `clean_accounts` only sweeps the `test-` prefix, so a
        # database with anything else in it must not turn this red.
        assert identity.account_count(session) == before + 1


@pytest.mark.neo4j
def test_both_credential_kinds_work_on_one_deployment(clean_accounts, invite_table, monkeypatch):
    """THE BRANCH'S CENTRAL CLAIM, AND NOTHING ASSERTED IT.

    A hybrid deployment -- `ACCESS_TOKENS` set for the DM AND accounts in use
    for the players -- is the state the spec names and the exact state in
    which the hoisted retry and the dropped `identify()` short-circuit matter.
    Every other test here configures one credential kind or the other, so both
    of those defects were invisible: the DM's key always worked, and the
    account path was never exercised beside it.
    """
    dm_key = "dm-hybrid-key-for-tests"
    monkeypatch.setattr(settings, "access_tokens", f"alice:{auth.fingerprint(dm_key)}")
    with neo4j_session() as session:
        code = _mint_or_skip(session, slug=invite_table, inviter="Chris")
    client = TestClient(app)

    taken = client.post(
        f"/invite/{code}/accept",
        json={"email": "test-hybrid@example.com", "password": PASSWORD},
    )
    assert taken.status_code == 200
    seat_token = taken.json()["token"]
    assert seat_token.startswith("tbl-")
    assert auth.gated()

    for label, token in (("dm key", dm_key), ("account token", seat_token)):
        answered = client.get("/api/table/books", headers={"Authorization": f"Bearer {token}"})
        assert answered.status_code == 200, f"{label} was refused"

    # And the deployment is still shut to somebody holding neither.
    assert client.get("/api/table/books").status_code == 401


def test_minting_an_invite_for_an_empty_slug_is_refused_not_a_500(monkeypatch):
    """`{"campaign": ""}` used to 500, and the 500 was the least of it.

    `dm_only` RETURNS EARLY ON A FALSY CAMPAIGN, so an empty slug walked
    straight past the DM check; `mint_invite` then found no `:Campaign` to
    MATCH and raised a bare `ValueError` out of the handler. Nothing was
    minted and nothing leaked, because there was no table to mint against --
    but the shape is a route whose authorisation can be skipped by sending an
    empty string, and the next route to reuse `dm_only` inherits it. Refused
    at the schema, so neither half is reachable.
    """
    monkeypatch.setattr(settings, "access_tokens", "")
    client = TestClient(app)
    assert client.post("/api/table/invite", json={"campaign": ""}).status_code == 422
