"""Comment share per file: (comment lines + docstring lines) / non-blank lines."""

from pathlib import Path

import guard_common as gc
from guard_source import classify

SCOPES = ("backend/", "scripts/")


def share(src):
    nonblank, comments, doc = classify(src)
    if not nonblank:
        return 0.0
    return round(len((comments | doc) & nonblank) / len(nonblank), 3)


def shares(root):
    root = Path(root)
    return {f: share((root / f).read_text()) for f in gc.tracked_py(root) if f.startswith(SCOPES)}
