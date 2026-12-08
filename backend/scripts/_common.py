"""What graph scripts share: one connection, the common arguments, and dry run or apply.

The connection is `core.database`'s, configured by `core.config`, never a script's own
driver. Every script that writes reports only, unless `--apply` is passed.
"""

from __future__ import annotations

import argparse

from backend.canon.ids import CANON_PLANE
from backend.core.database import neo4j_session, read_only_session

__all__ = [
    "add_book",
    "add_plane",
    "add_write_mode",
    "neo4j_session",
    "read_only_session",
    "script_parser",
]


def script_parser(doc: str | None) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(
        description=doc, formatter_class=argparse.RawDescriptionHelpFormatter
    )


def add_write_mode(parser: argparse.ArgumentParser, what: str) -> None:
    """`--apply` writes; `--dry-run` (the default) reports. Never both."""
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help=f"{what}. Without it, nothing changes.")
    mode.add_argument("--dry-run", action="store_true", help="Report only. The default.")


def add_book(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--book", default="", help="Book slug, e.g. kftgv. Omitted: every book.")


def add_plane(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--plane", default=CANON_PLANE)
