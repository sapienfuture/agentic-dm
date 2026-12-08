"""Python dead code (vulture). CI-only: it parses every tracked file."""

from pathlib import Path

import guard_common as gc
import vulture


def findings(root):
    root = Path(root)
    v = vulture.Vulture()
    v.scavenge([str(root / f) for f in gc.tracked_py(root)])
    keys = set()
    for item in v.get_unused_code():
        rel = Path(item.filename).resolve().relative_to(root.resolve()).as_posix()
        keys.add(f"{rel}::{item.name}::{item.typ.replace('_', '-')}")
    return sorted(keys)
