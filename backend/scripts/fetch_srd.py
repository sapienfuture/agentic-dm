#!/usr/bin/env python3
"""Download a pinned, openly licensed rules PDF into data/ and check its checksum.

    uv run python -m backend.scripts.fetch_srd            # SRD 5.2.1
    uv run python -m backend.scripts.fetch_srd --doc srd52 --dest data

Idempotent: a copy already on disk with the right checksum is left alone, and a
damaged one is replaced. The PDF is never committed (`data/` is gitignored).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from backend.system.dnd5e import RULE_DOCUMENTS, RuleDocument


class ChecksumMismatch(Exception):
    """The downloaded file is not the one the document pins."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(doc: RuleDocument, dest: Path) -> Path:
    if not (doc.url and doc.sha256):
        raise ValueError(f"{doc.key} has no pinned URL and checksum to fetch")
    dest = Path(dest)
    path = dest / doc.filename
    if path.exists() and _sha256(path) == doc.sha256:
        return path

    dest.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    with urllib.request.urlopen(doc.url) as response, partial.open("wb") as out:
        for chunk in iter(lambda: response.read(1 << 20), b""):
            out.write(chunk)
    got = _sha256(partial)
    if got != doc.sha256:
        partial.unlink()
        raise ChecksumMismatch(f"{doc.key}: expected {doc.sha256}, downloaded {got}")
    partial.replace(path)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doc", default="srd52", choices=sorted(RULE_DOCUMENTS))
    parser.add_argument("--dest", default="data")
    args = parser.parse_args()
    try:
        path = fetch(RULE_DOCUMENTS[args.doc], Path(args.dest))
    except (ChecksumMismatch, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
