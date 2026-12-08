"""Getting in: signing in, and taking a seat you were offered.

These routes live outside `/api` so `ReaderGate`'s rule (everything under `/api`
needs a credential) stays absolute. None returns any book text. There is
deliberately no registration route: accounts come only from a DM-issued invite.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from backend.api import auth
from backend.campaign import identity
from backend.core.database import neo4j_session

router = APIRouter(tags=["Access"])

#: Length makes scrypt the slow part of an attack; no composition rules.
MIN_PASSWORD = 12


class _WithEmail(BaseModel):
    """Not `EmailStr` (avoids a dependency); catches typos that lock an account out."""

    email: str

    @field_validator("email")
    @classmethod
    def looks_like_an_address(cls, v: str) -> str:
        v = v.strip()
        if "@" not in v or v.startswith("@") or v.endswith("@"):
            raise ValueError("that does not look like an email address")
        return v


class Credentials(_WithEmail):
    """Accepting an invite, the one place an account is made.

    `MIN_PASSWORD` applies to new passwords only; `LoginAttempt` must not 422
    an older account.
    """

    password: str = Field(min_length=MIN_PASSWORD)


class LoginAttempt(_WithEmail):
    """No length rule: a wrong password is a 401, not a 422 that leaks its length."""

    password: str


@router.post("/auth/login")
def login(body: LoginAttempt) -> dict:
    with neo4j_session() as session:
        token = identity.authenticate(session, email=body.email, password=body.password)
    if not token:
        # One message for both failures, so strangers can't enumerate accounts.
        raise HTTPException(status_code=401, detail="that email and password do not match")
    return {"token": token, "email": body.email.lower()}


@router.get("/invite/{code}")
def read_invite(code: str) -> dict:
    """Answers before the gate, the way `/health` does."""
    with neo4j_session() as session:
        found = identity.read_invite(session, code=code)
    if not found:
        raise HTTPException(status_code=404, detail="that invitation is not open")
    return found


@router.post("/invite/{code}/accept")
def accept_invite(code: str, body: Credentials) -> dict:
    # One transaction (see `identity.redeem_invite`): rollback means a bad email
    # never burns the code.
    with neo4j_session() as session:
        try:
            token = session.execute_write(
                lambda tx: identity.redeem_invite(
                    tx, code=code, email=body.email, password=body.password
                )
            )
        except identity.InviteSpent:
            raise HTTPException(status_code=410, detail="that invitation has been used")
        except identity.EmailTaken:
            # Its own message so the frontend can route a returning player to sign-in.
            raise HTTPException(
                status_code=409,
                detail="that email already has an account here; sign in first",
            )
    # The gate closes on the first account, not at the next restart.
    auth.note_account_created()
    return {"token": token, "email": body.email.lower()}
