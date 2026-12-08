"""Issue a reader token to one person.

    uv run python -m backend.scripts.mint_token alice

Prints the token once and the environment entry to keep; the token is stored
nowhere. Revoke by dropping the line and minting another. One per person, never a
shared password: access lists people the DM confirmed own the books.
"""

from __future__ import annotations

import argparse
import sys

from backend.api.auth import fingerprint, mint_token
from backend.core.config import settings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("who", help="Whose token this is. For your records only.")
    args = parser.parse_args()

    who = args.who.strip()
    # The name lands in a comma- and colon-separated list, so it may hold neither.
    if not who or "," in who or ":" in who:
        print("a name, holding no comma and no colon", file=sys.stderr)
        return 2

    token = mint_token()
    entry = f"{who}:{fingerprint(token)}"

    existing = (settings.access_tokens or "").strip().rstrip(",")
    combined = f"{existing},{entry}" if existing else entry

    print(f"\ntoken for {who} -- give them this, it is shown once:\n")
    print(f"    {token}\n")
    print("ACCESS_TOKENS, with everyone who already had one:\n")
    print(f"    {combined}\n")
    if not existing:
        print("(nothing was configured before, so this is the first reader.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
