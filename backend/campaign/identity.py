"""Accounts: who a person is, across browsers and across campaigns.

An account is not a seat (`roles.py` decides seats). An `:Account` carries no
campaign property and never will.
"""

from __future__ import annotations

import secrets

from backend.api import accounts
from backend.api.accounts import fingerprint

CREATE = """
MERGE (a:Account {email: $email})
  ON CREATE SET a.pw_hash = $pw_hash, a.token_fp = $token_fp, a.created = datetime()
  ON MATCH  SET a.existed = true
RETURN coalesce(a.existed, false) AS existed
"""

FIND = "MATCH (a:Account {email: $email}) RETURN a.pw_hash AS pw_hash"

SET_TOKEN = "MATCH (a:Account {email: $email}) SET a.token_fp = $token_fp RETURN a.email AS email"

BY_TOKEN = "MATCH (a:Account {token_fp: $token_fp}) RETURN a.email AS email"

COUNT = "MATCH (a:Account) RETURN count(a) AS n"

#: A real hash of an unknown password, so an unknown-email login still pays
#: scrypt's cost: equal timing keeps account existence from leaking.
_DUMMY_HASH = accounts.hash_password(secrets.token_hex(32))


class EmailTaken(ValueError):
    """Somebody already registered this address."""


def _normalise(email: str) -> str:
    """Addresses are matched without case, so one person gets one account."""
    return email.strip().lower()


def create_account(tx, *, email: str, password: str) -> str:
    """Register, and return the one plaintext token this ever produces.

    Hashing before the existence check is deliberate: checking first makes taken
    addresses answer faster, a timing oracle. Do not "optimise" this.
    """
    email = _normalise(email)
    if not email or not password:
        raise ValueError("an account needs an email and a password")
    token = accounts.mint_account_token()
    row = tx.run(
        CREATE,
        {
            "email": email,
            "pw_hash": accounts.hash_password(password),
            "token_fp": fingerprint(token),
        },
    ).single()
    if row and row["existed"]:
        # Address taken; clear the flag so a later attempt reads the same.
        tx.run("MATCH (a:Account {email: $email}) REMOVE a.existed", {"email": email})
        raise EmailTaken(email)
    return token


def authenticate(tx, *, email: str, password: str) -> str:
    """A fresh token (replacing the last) if the password is right, else `""`.

    `verify_password` runs on every call, unknown email included, so timing
    cannot reveal which accounts exist.
    """
    email = _normalise(email)
    row = tx.run(FIND, {"email": email}).single()
    stored = (row["pw_hash"] if row else None) or _DUMMY_HASH
    verified = accounts.verify_password(password, stored)
    if row is None or not verified:
        return ""
    token = accounts.mint_account_token()
    tx.run(SET_TOKEN, {"email": email, "token_fp": fingerprint(token)})
    return token


def who_holds(tx, *, token_fp: str) -> str:
    """The email behind this token fingerprint, or `""`."""
    if not token_fp:
        return ""
    row = tx.run(BY_TOKEN, {"token_fp": token_fp}).single()
    return (row["email"] if row else "") or ""


def account_count(tx) -> int:
    """How many accounts exist; read at startup for `auth.gated`."""
    row = tx.run(COUNT).single()
    return int(row["n"]) if row else 0


MINT_INVITE = """
MATCH (c:Campaign {slug: $slug})
CREATE (i:Invite {code: $code, inviter: $inviter, created: datetime(), spent: false})
CREATE (i)-[:TO]->(c)
RETURN i.code AS code
"""

READ_INVITE = """
MATCH (i:Invite {code: $code, spent: false})-[:TO]->(c:Campaign)
RETURN c.slug AS campaign, coalesce(c.name, c.slug) AS campaign_name, i.inviter AS inviter
"""

#: MERGEs an `:InviteClaim` rather than `SET spent = true` on the invite: a
#: MATCH does not re-check `spent` at write time, so two racing accepts could
#: both succeed. The `invite_claim_code` uniqueness constraint makes one win.
CLAIM_INVITE = """
MATCH (i:Invite {code: $code})-[:TO]->(c:Campaign)
MERGE (claim:InviteClaim {code: $code})
  ON CREATE SET claim.created = datetime(), i.spent = true
  ON MATCH  SET claim.already_claimed = true
RETURN c.slug AS campaign, coalesce(c.name, c.slug) AS campaign_name,
       i.inviter AS inviter, coalesce(claim.already_claimed, false) AS already_claimed
"""


class InviteSpent(ValueError):
    """This code has already been used."""


def mint_invite(tx, *, slug: str, inviter: str) -> str:
    """A code for one person, for one table. MATCHes the campaign, never MERGEs."""
    code = secrets.token_urlsafe(18)
    row = tx.run(MINT_INVITE, {"slug": slug, "code": code, "inviter": inviter}).single()
    if not row:
        raise ValueError(f"no campaign {slug!r} to invite anybody to")
    return code


def read_invite(tx, *, code: str) -> dict:
    """What a stranger may learn from a code: whose game and its name. Nothing else."""
    row = tx.run(READ_INVITE, {"code": code}).single()
    return dict(row) if row else {}


def redeem_invite(tx, *, code: str, email: str, password: str) -> str:
    """Claim the code, make the account, and seat it. Returns the token.

    `tx` must be a managed transaction (`execute_write`), never a bare session:
    claim, account and seat land together or not at all, so a failed signup
    does not burn the code or leave a seatless account.
    """
    from backend.campaign import roles

    row = tx.run(CLAIM_INVITE, {"code": code}).single()
    if not row or row["already_claimed"]:
        raise InviteSpent(code)
    token = create_account(tx, email=email, password=password)
    roles.seat(tx, slug=row["campaign"], reader=_normalise(email), role="player")
    return token
