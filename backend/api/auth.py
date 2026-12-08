"""Who may read the graph, and how the API knows.

The graph holds two published books' prose, so the API itself is gated (a login
wall on the web app alone would leave the API URL serving the books). One token
per person, issued by the DM, so access can be revoked per reader; tokens are
stored only as SHA-256, and `mint_token` alone sees the plaintext.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time

from fastapi import Header, HTTPException

from backend.core.config import settings

logger = logging.getLogger(__name__)

#: Paths that answer before the gate: health, docs, and `/auth/login` so a
#: returning player can get a token back. None returns book text.
#: There must be NO `/auth/register`: open registration is a self-minted reader
#: credential. Accounts are created only by `POST /invite/{code}/accept`, which
#: needs a DM-issued code.
OPEN_PATHS = frozenset({"/health", "/", "/docs", "/openapi.json", "/redoc", "/auth/login"})


def fingerprint(token: str) -> str:
    """The stored form of a token. SHA-256, hex, lower case."""
    return hashlib.sha256(token.encode()).hexdigest()


def mint_token() -> str:
    """A new 256-bit token for one person. Printed once, never stored in the clear."""
    return f"dm-{secrets.token_urlsafe(32)}"


class MisconfiguredTokens(RuntimeError):
    """`ACCESS_TOKENS` is set and none of it parses.

    Open-when-unset must not cover a malformed value: that would leave the gate
    open while the frontend's token still works, so nobody notices.
    """


def readers() -> dict[str, str]:
    """`{fingerprint: who}`, read from the environment.

    Configured as `ACCESS_TOKENS="alice:<sha256>,bob:<sha256>"`. The name is for
    the DM's records and is never shown to a caller.
    """
    found: dict[str, str] = {}
    raw = (settings.access_tokens or "").strip()
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        who, _, digest = entry.partition(":")
        found[digest.strip().lower()] = who.strip()
    if raw and not found:
        raise MisconfiguredTokens(
            "ACCESS_TOKENS is set but no entry parses as `name:sha256`. "
            "Refusing to serve, because the alternative is serving two "
            "published books to anyone at all."
        )
    return found


def identify(token: str) -> str:
    """Whose token this is, or `""`.

    DM keys (constant-time env compare) are checked before account tokens
    (a graph lookup). A graph failure returns `""`: fail closed as a 401, not a 500.
    """
    if not token:
        return ""
    offered = fingerprint(token)
    who = ""
    for digest, name in readers().items():
        if hmac.compare_digest(offered, digest):
            who = name
    if who:
        return who
    from backend.campaign import identity
    from backend.core.database import read_only_session

    try:
        with read_only_session() as session:
            return identity.who_holds(session, token_fp=offered)
    except Exception:
        logger.exception("could not check an account token against the graph; refusing it")
        return ""


#: Whether any :Account exists. Cached because `gated()` runs on every request;
#: primed at startup and set by `note_account_created`.
_ACCOUNTS_EXIST = False

#: Whether `_ACCOUNTS_EXIST` has ever been read successfully. False means
#: "don't know", not "no": `gated()` retries an unprimed cache.
_PRIMED = False

#: Whether the last priming attempt raised. Three states: never asked is OPEN
#: (local dev, tests); asked and failed is CLOSED (otherwise the window before
#: the retry notices recovery would serve the DM view to anyone); succeeded uses
#: the answer.
_PRIME_FAILED = False

#: `time.monotonic()` at the last priming attempt; monotonic so a wall-clock
#: jump can't make retries fire on every request.
_LAST_PRIME_ATTEMPT = 0.0

#: Seconds between priming retries: notices a recovered graph quickly without a
#: round-trip per request.
_PRIME_RETRY_SECONDS = 5.0


def note_account_created() -> None:
    """Called after an account is created, so the gate closes at once.

    Its only caller is `POST /invite/{code}/accept` (see `OPEN_PATHS`).
    """
    global _ACCOUNTS_EXIST
    _ACCOUNTS_EXIST = True


def prime_account_cache() -> None:
    """Read `_ACCOUNTS_EXIST` from the graph, and remember whether it worked.

    Unknown is retried by `gated()`, not trusted: a boot that raced Neo4j must
    not leave the gate open. A failure is recorded (fails closed, see
    `_PRIME_FAILED`) and logged.
    """
    global _ACCOUNTS_EXIST, _PRIMED, _PRIME_FAILED
    try:
        from backend.campaign import identity
        from backend.core.database import read_only_session

        with read_only_session() as session:
            _ACCOUNTS_EXIST = identity.account_count(session) > 0
        _PRIMED = True
        _PRIME_FAILED = False
    except Exception:
        # Recorded so `gated()` can tell "unanswerable" from "never asked".
        _PRIME_FAILED = True
        logger.exception("could not read the account count from the graph; will retry")


def gated() -> bool:
    """Whether this deployment refuses anonymous callers.

    Either credential kind closes it: accounts alone must close the gate.
    The rate-limited retry of an unprimed cache runs BEFORE the env check, so a
    hybrid deployment (tokens and accounts) still repairs a failed boot prime.
    Three states, see `_PRIME_FAILED`.
    """
    global _LAST_PRIME_ATTEMPT
    if not _PRIMED:
        now = time.monotonic()
        if now - _LAST_PRIME_ATTEMPT >= _PRIME_RETRY_SECONDS:
            _LAST_PRIME_ATTEMPT = now
            prime_account_cache()
    if readers():
        return True
    if _PRIME_FAILED:
        return True
    return _ACCOUNTS_EXIST


def reader_of(request) -> str:
    """Whose request this is, as the gate decided it.

    Read from the scope, never re-derived, so routes can't disagree with the
    gate. Empty when the deployment is open (nobody had to be identified).
    """
    return request.scope.get("reader", "") if request is not None else ""


def require_reader(authorization: str = Header(default="")) -> str:
    """A FastAPI dependency: the caller's name, or 401.

    Open only when neither credential kind is configured: branches on `gated()`
    so it can never disagree with `ReaderGate` about what "open" means.
    """
    if not gated():
        return "anyone (no tokens or accounts configured)"
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(
            status_code=401,
            detail="this deployment is private; a reader token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    who = identify(token.strip())
    if not who:
        raise HTTPException(status_code=401, detail="that token is not one of ours")
    return who
