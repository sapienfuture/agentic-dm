"""FastAPI application entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.api import auth

#: Only data and types are imported by name; callables are reached as `auth.<name>`
#: so tests can monkeypatch them (see `ReaderGate`).
from backend.api.auth import (
    OPEN_PATHS,
    MisconfiguredTokens,
)
from backend.api.routes import access, homebrew, lab, solo, table
from backend.core.config import settings


class ReaderGate:
    """Refuse anything under `/api` without a reader token.

    Raw ASGI, not a route dependency, so HTTP and WebSocket scopes get the same
    rule. A browser can't set headers on a WebSocket handshake; if one is wired
    up it needs a real handshake, never a token in the query string (proxy logs).

    `gated`/`identify` can block on Neo4j, so they run in the threadpool rather
    than stalling the event loop. Called as `auth.<name>` so monkeypatching works.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        if not await run_in_threadpool(auth.gated):
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        # Exact-match set can't express `/invite/{code}`; an anchored prefix can,
        # and nothing under `/api` matches it, so every `/api` path stays gated.
        if path in OPEN_PATHS or path.startswith("/invite/"):
            await self.app(scope, receive, send)
            return

        # Preflight carries no Authorization header by design and no book text;
        # CORS decides whether it is answered.
        if scope["type"] == "http" and scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        offered = ""
        for key, value in scope.get("headers", []):
            if key == b"authorization":
                scheme, _, token = value.decode("latin-1").partition(" ")
                if scheme.lower() == "bearer":
                    offered = token.strip()
                break

        who = await run_in_threadpool(auth.identify, offered)
        if who:
            # Stash who it is on the scope so routes and logs know the caller.
            scope["reader"] = who
            await self.app(scope, receive, send)
            return

        # No WebSocket route exists today; this keeps any future one gated.
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse(
            {"detail": "this deployment is private; a reader token is required"},
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )
        await response(scope, receive, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup/shutdown."""
    # Startup: ensure data directories exist
    settings.pdf_dir.mkdir(parents=True, exist_ok=True)
    settings.transcript_dir.mkdir(parents=True, exist_ok=True)
    settings.audio_dir.mkdir(parents=True, exist_ok=True)

    # Report gating at startup. A malformed ACCESS_TOKENS stops the process
    # rather than opening the gate; unset is a deliberate open.
    try:
        known = auth.readers()
    except MisconfiguredTokens as exc:
        print(f"[auth] REFUSING TO START -- {exc}")
        raise
    auth.prime_account_cache()
    if known or auth.gated():
        # Names, not just a count, so a stale key is visible.
        named = ", ".join(sorted(known.values())) or "none"
        print(
            f"[auth] gated -- {len(known)} env key(s): {named}; "
            f"accounts: {auth._ACCOUNTS_EXIST}"
        )
    else:
        print("[auth] OPEN -- no ACCESS_TOKENS and no accounts; every endpoint answers anyone")

    yield

    # Shutdown: cleanup if needed
    pass


app = FastAPI(
    title="D&D DM Assistant",
    description="AI-powered Dungeon Master Assistant with RAG and Knowledge Graph",
    version="0.1.0",
    lifespan=lifespan,
)

# Last added is outermost: CORS wraps the gate so a 401 reaches the browser as
# a 401, not an opaque CORS failure.
app.add_middleware(ReaderGate)

_origins = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    # Bearer tokens, not cookies; credentials with "*" origins is forbidden anyway.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# `lab` is the research console, `homebrew` the drafting flow, `table` the product.
app.include_router(lab.router, prefix="/api/lab", tags=["Agent Lab"])
app.include_router(homebrew.router, prefix="/api/homebrew", tags=["Homebrew"])
app.include_router(table.router, prefix="/api/table", tags=["Table"])
app.include_router(solo.router, prefix="/api/solo", tags=["Solo"])
# No prefix: these answer callers with no credential yet (see `access.py`).
app.include_router(access.router)


@app.get("/")
async def root():
    """Health check endpoint."""
    return {
        "status": "ok",
        "service": "D&D DM Assistant",
        "version": "0.1.0",
    }


@app.get("/health")
async def health():
    """Detailed health check."""
    return {
        "status": "healthy",
        "components": {
            "api": "ok",
            "openai": "configured" if settings.openai_api_key else "missing",
            "model": (
                "missing key" if settings.model_auth == "api_key"
                and not settings.anthropic_api_key else settings.model_auth
            ),
        },
    }
