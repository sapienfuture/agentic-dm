#!/usr/bin/env python3
"""Strategy numbers: read-only counts from GitHub for a date range.

Prints merged PRs per roadmap area (from the docs/plans/*.md file the PR body
links, else "unlinked"), the share of merged PRs that touch only tooling, ready
PRs waiting on Seth with their age, and drafts idle more than a day. The logic is
pure functions over fetched JSON; only `fetch_*` calls `gh api`.

Usage: uv run python tools/workflow/strategy_numbers.py [--days 7] [--repo owner/name]
"""

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime, timedelta

PLAN_LINK = re.compile(r"docs/plans/([\w.-]+?)\.md")
TOOLING = (".claude/", ".github/", "docs/", "tools/", "AGENTS.md", "CONSTRAINTS.md")


def area_of(body):
    m = PLAN_LINK.search(body or "")
    return m.group(1) if m else "unlinked"


def merged_by_area(prs):
    out = {}
    for p in prs:
        out.setdefault(area_of(p.get("body")), []).append(p["number"])
    return out


def is_tooling_only(files):
    return bool(files) and all(f.startswith(TOOLING) for f in files)


def tooling_share(prs):
    if not prs:
        return 0.0
    return sum(is_tooling_only(p.get("files", [])) for p in prs) / len(prs)


def _when(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _age_days(stamp, now):
    return (now - _when(stamp)).days


def waiting_on_seth(prs, now):
    """Ready (not draft) open PRs with their age in days since opened."""
    return [(p["number"], _age_days(p["created_at"], now)) for p in prs if not p["draft"]]


def idle_drafts(prs, now):
    """Draft PRs untouched for more than a day, with days idle."""
    idle = [(p["number"], _age_days(p["updated_at"], now)) for p in prs if p["draft"]]
    return [(n, d) for n, d in idle if d > 1]


def render(merged, ready, drafts, now, days=7):
    lines = [f"Strategy numbers: last {days} days to {now:%Y-%m-%d}", ""]
    lines.append(f"Merged PRs: {len(merged)}")
    for area, nums in sorted(merged_by_area(merged).items()):
        lines.append(f"  {area}: {len(nums)}")
    lines.append(f"Tooling-only share of merged PRs: {tooling_share(merged):.0%}")
    lines.append("Ready PRs waiting on Seth:")
    lines += [f"  #{n}: {d} days" for n, d in waiting_on_seth(ready, now)] or ["  none"]
    lines.append("Drafts idle more than a day:")
    lines += [f"  #{n}: {d} days" for n, d in idle_drafts(drafts, now)] or ["  none"]
    return "\n".join(lines)


def _gh(path):
    out = subprocess.run(
        ["gh", "api", "--paginate", path], capture_output=True, text=True, check=True
    ).stdout
    # --paginate prints one JSON array per page.
    return [x for page in re.split(r"(?<=\])\s*(?=\[)", out.strip()) for x in json.loads(page)]


def _files(repo, number):
    return [f["filename"] for f in _gh(f"repos/{repo}/pulls/{number}/files?per_page=100")]


def fetch(repo, since):
    closed = _gh(f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100")
    recent = [p for p in closed if p.get("merged_at") and _when(p["merged_at"]) >= since]
    merged = [{**p, "files": _files(repo, p["number"])} for p in recent]
    open_prs = _gh(f"repos/{repo}/pulls?state=open&per_page=100")
    return merged, open_prs


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--repo", default=None, help="owner/name; default from `gh repo view`")
    args = ap.parse_args()
    repo = args.repo or subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    now = datetime.now(UTC)
    merged, open_prs = fetch(repo, now - timedelta(days=args.days))
    print(render(merged, open_prs, open_prs, now, args.days))


if __name__ == "__main__":
    main()
