"""Who a person is, as distinct from what they may reach (that is `auth.py`).

Passwords use stdlib scrypt rather than a new dependency.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets

SCRYPT_N = 2**14  # deliberately slow: ~50ms a login, costly across stolen hashes
SCRYPT_R = 8
SCRYPT_P = 1
_DKLEN = 32
_SALT_BYTES = 16


def fingerprint(token: str) -> str:
    """The stored form of a token. SHA-256, hex, lower case."""
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    """The stored form. `salt` is a seam for tests, never for callers.

    Self-describing: n, r and p travel with the hash, so raising the work factor
    later doesn't invalidate existing rows.
    """
    salt = salt if salt is not None else os.urandom(_SALT_BYTES)
    dk = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=_DKLEN
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Whether this password produced that stored form.

    A malformed stored value is a failed login, never a 500 that leaks the
    database's shape to a stranger.
    """
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    _, n, r, p, salt_hex, dk_hex = parts
    try:
        dk = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(bytes.fromhex(dk_hex)),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk.hex(), dk_hex)


def mint_account_token() -> str:
    """A session credential for one account, printed once and stored hashed.

    `tbl-` (vs a DM key's `dm-`) so a key says which credential kind it is.
    """
    return f"tbl-{secrets.token_urlsafe(32)}"
