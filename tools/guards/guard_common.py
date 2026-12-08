"""Shared machinery for the shrink-only guards (CONSTRAINTS.md, "Ratchets").

A ratchet is a baseline file holding today's offenders. A check fails on a NEW
offender, fails on a STALE entry (in the baseline but no longer offending, so
the baseline must be shrunk), fails if the baseline is unsorted, and fails if
the baseline holds anything origin/main's copy lacks (a hand edit cannot grow
it). GUARDS_WRITE_BASELINE=1 rewrites a baseline from a fresh count, and
refuses while there is anything new.

Baseline keys never carry line numbers: they drift on every edit.
"""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINES = ROOT / "tools" / "guards" / "baselines"
WRITE_ENV = "GUARDS_WRITE_BASELINE"

#: A file's comment share may sit this far above its baseline (rounding noise).
SHARE_TOLERANCE = 0.001
#: A baseline share this far above the fresh one is stale: shrink it.
SHARE_STALE_DROP = 0.02
#: A file with no baseline entry may not be chattier than this.
SHARE_NEW_FILE_MAX = 0.25


def tracked_py(root):
    """Git-tracked .py files outside data/, relative, sorted, that still exist."""
    out = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=root, capture_output=True, text=True, check=True
    ).stdout
    return sorted(
        f
        for f in out.splitlines()
        if f and not f.startswith("data/") and (Path(root) / f).is_file()
    )


def main_json(root, rel, ref="origin/main"):
    """The baseline as origin/main has it, or None when main has no copy yet."""
    p = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=root, capture_output=True, text=True)
    if p.returncode != 0:
        return None
    return json.loads(p.stdout)


def _flatten(counts):
    return {f"{path}::{cat}": n for path, cats in counts.items() for cat, n in cats.items()}


def list_problems(current, baseline, main, label):
    problems = []
    if baseline != sorted(set(baseline)):
        problems.append(f"{label}: baseline must be sorted with no repeated entries")
    base, now = set(baseline), set(current)
    for k in sorted(now - base):
        problems.append(f"{label}: NEW offender (fix it; never add to the baseline): {k}")
    for k in sorted(base - now):
        problems.append(
            f"{label}: STALE baseline entry (no longer offends; shrink the baseline): {k}"
        )
    if main is not None:
        for k in sorted(base - set(main)):
            problems.append(f"{label}: baseline grew against origin/main: {k}")
    return problems


def _counts_diff(current, baseline):
    cur, base = _flatten(current), _flatten(baseline)
    added = [
        f"{k} ({cur[k]} now, {base.get(k, 0)} in baseline)"
        for k in sorted(cur)
        if cur[k] > base.get(k, 0)
    ]
    gone = [
        f"{k} ({cur.get(k, 0)} now, {base[k]} in baseline)"
        for k in sorted(base)
        if cur.get(k, 0) < base[k]
    ]
    return added, gone


def counts_problems(current, baseline, main, label):
    added, gone = _counts_diff(current, baseline)
    problems = [f"{label}: NEW (fix it; never add to the baseline): {a}" for a in added]
    problems += [f"{label}: STALE (fewer than the baseline; shrink it): {g}" for g in gone]
    if main is not None:
        base, old = _flatten(baseline), _flatten(main)
        for k in sorted(base):
            if base[k] > old.get(k, 0):
                problems.append(f"{label}: baseline grew against origin/main: {k}")
    return problems


def _shares_diff(current, baseline):
    added, gone = [], []
    for p in sorted(current):
        if p in baseline:
            if current[p] > baseline[p] + SHARE_TOLERANCE:
                added.append(f"{p}: share {current[p]} is above its baseline {baseline[p]}")
        elif current[p] > SHARE_NEW_FILE_MAX:
            added.append(f"{p}: new file with share {current[p]} (limit {SHARE_NEW_FILE_MAX})")
    for p in sorted(baseline):
        if p not in current:
            gone.append(f"{p}: file is gone")
        elif baseline[p] - current[p] >= SHARE_STALE_DROP - 1e-9:
            gone.append(f"{p}: share fell from {baseline[p]} to {current[p]}")
    return added, gone


def shares_problems(current, baseline, main, label):
    added, gone = _shares_diff(current, baseline)
    problems = [
        f"{label}: NEW (cut the comments or write less; never raise the baseline): {a}"
        for a in added
    ]
    problems += [f"{label}: STALE (shrink the baseline): {g}" for g in gone]
    if main is not None:
        for p in sorted(baseline):
            if p not in main:
                problems.append(f"{label}: baseline grew against origin/main (new entry): {p}")
            elif baseline[p] > main[p] + SHARE_TOLERANCE:
                problems.append(f"{label}: baseline grew against origin/main: {p}")
    return problems


KINDS = {
    "list": (list_problems, lambda cur, base: (sorted(set(cur) - set(base)), None)),
    "counts": (counts_problems, lambda cur, base: (_counts_diff(cur, base)[0], None)),
    "shares": (shares_problems, lambda cur, base: (_shares_diff(cur, base)[0], None)),
}


def _dump(kind, current, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "list":
        current = sorted(set(current))
    path.write_text(json.dumps(current, indent=2, sort_keys=True) + "\n")


def ratchet(kind, current, baseline_path, main_loader, label):
    """Check `current` against the baseline file; with the write switch, rewrite it.

    `main_loader` returns origin/main's copy of the baseline (or None).
    Returns a list of problems; empty means pass.
    """
    path = Path(baseline_path)
    problems_fn, new_fn = KINDS[kind]
    exists = path.is_file()
    baseline = json.loads(path.read_text()) if exists else None
    if os.environ.get(WRITE_ENV) == "1":
        if baseline is None:
            _dump(kind, current, path)
            return []
        added = new_fn(current, baseline)[0]
        if added:
            return [
                f"{label}: refusing to write the baseline, there is something new. Fix it instead:"
            ] + [f"  {a}" for a in added]
        if kind == "shares":  # a file with no entry stays unlisted; entries only shrink
            current = {p: v for p, v in current.items() if p in baseline}
        _dump(kind, current, path)
        return []
    if baseline is None:
        return [f"{label}: baseline {path.name} is missing; create it with {WRITE_ENV}=1"]
    problems = problems_fn(current, baseline, main_loader(), label)
    if problems:
        problems.append(
            f"(to shrink a baseline after cleanup: {WRITE_ENV}=1 uv run pytest tests/test_guards)"
        )
    return problems
