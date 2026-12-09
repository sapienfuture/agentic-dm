"""Python dead code (vulture). CI-only: it parses every tracked file."""

from pathlib import Path

import guard_common as gc
import vulture

#: Functions a framework calls by decoration: FastAPI routes, pytest fixtures, and pytest
#: hooks marked `@pytest.hookimpl` (pytest calls every hook by name).
IGNORE_DECORATORS = [
    "@router.*", "@app.*", "@pytest.fixture*", "@pytest_asyncio.fixture*", "@pytest.hookimpl*",
]

#: Module-level names pytest reads.
IGNORE_NAMES = ["pytestmark"]


def findings(root):
    root = Path(root)
    v = vulture.Vulture(ignore_decorators=IGNORE_DECORATORS, ignore_names=IGNORE_NAMES)
    v.scavenge([str(root / f) for f in gc.tracked_py(root)])
    keys = set()
    for item in v.get_unused_code():
        rel = Path(item.filename).resolve().relative_to(root.resolve()).as_posix()
        keys.add(f"{rel}::{item.name}::{item.typ.replace('_', '-')}")
    return sorted(keys)
