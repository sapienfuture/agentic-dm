#!/usr/bin/env python3
"""Close-out check: which of the day's threads are clear? Read-only.

Input: a JSON file (array, or {"threads": [...]}) the coordinator writes from
list_threads: {title, prs: [n], plan: "docs/plans/x.md", running, open_cards: [..],
can_resolve: bool}. No message text. PR state is read through `gh api`.

A thread is clear only when its PRs are merged or closed (or, for a plan-only
thread, its plan is on main), nothing runs, and no card is unanswered. Prints four
parts (clear; clear but only Seth can click; waiting; day verdict) and a
Signature line. With --last <signature> and no change it prints one "quiet:" line
and exits 2.

Usage: uv run python tools/workflow/close_out_check.py --threads f.json [--last SIG]
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path


def judge_thread(thread, pr_states, plan_landed=None):
    """Return {title, status: clear|waiting, owner, why}."""
    title = thread["title"]
    waits = []  # (why, owner)
    for n in thread.get("prs", []):
        p = pr_states.get(n)
        if p is None:
            waits.append((f"PR #{n} could not be read", "coordinator"))
        elif p["state"] == "OPEN":
            if p.get("draft"):
                waits.append((f"PR #{n} is a draft", title))
            else:
                waits.append((f"PR #{n} is ready, waits on merge", "Seth"))
    if not thread.get("prs") and thread.get("plan") and plan_landed is not True:
        waits.append((f"plan {thread['plan']} is not on main", title))
    if thread.get("running"):
        waits.append((f"still running: {thread['running']}", title))
    for card in thread.get("open_cards", []):
        waits.append((f"unanswered card: {card}", "Seth"))
    if waits:
        why = "; ".join(w for w, _ in waits)
        owner = "Seth" if any(o == "Seth" for _, o in waits) else waits[0][1]
        return {"title": title, "status": "waiting", "owner": owner, "why": why}
    can_resolve = thread.get("can_resolve", True)
    return {"title": title, "status": "clear", "owner": None, "why": "", "can_resolve": can_resolve}


def judge_day(threads, pr_states, plan_landed=lambda path: None):
    judged = [judge_thread(t, pr_states, plan_landed(t["plan"]) if t.get("plan") else None)
              for t in threads]
    judged.sort(key=lambda j: j["title"])
    clear = [j for j in judged if j["status"] == "clear" and j["can_resolve"]]
    clicks = [j for j in judged if j["status"] == "clear" and not j["can_resolve"]]
    waiting = [j for j in judged if j["status"] == "waiting"]
    verdict = "waiting" if waiting else ("seth-clicks" if clicks else "clear")
    return {"clear": clear, "seth_clicks": clicks, "waiting": waiting, "verdict": verdict}


def signature(verdict):
    """A stable hash of the verdict content."""
    key = {
        "verdict": verdict["verdict"],
        "clear": sorted(j["title"] for j in verdict["clear"]),
        "seth_clicks": sorted(j["title"] for j in verdict["seth_clicks"]),
        "waiting": sorted((j["title"], j["owner"], j["why"]) for j in verdict["waiting"]),
    }
    return hashlib.sha1(json.dumps(key, sort_keys=True).encode()).hexdigest()[:12]


def render(verdict):
    lines = [f"Clear ({len(verdict['clear'])})"]
    lines += [f"  {j['title']}" for j in verdict["clear"]] or ["  none"]
    lines.append(f"Only Seth can click ({len(verdict['seth_clicks'])})")
    lines += [f"  {j['title']}" for j in verdict["seth_clicks"]] or ["  none"]
    lines.append(f"Waiting ({len(verdict['waiting'])})")
    lines += [f"  {j['title']}: {j['why']} (owner: {j['owner']})" for j in verdict["waiting"]] or [
        "  none"
    ]
    lines.append(f"Day verdict: {verdict['verdict']}")
    lines.append(f"Signature: {signature(verdict)}")
    return "\n".join(lines) + "\n"


def run(threads_file, last, pr_states, plan_landed):
    try:
        data = json.loads(Path(threads_file).read_text())
        threads = data["threads"] if isinstance(data, dict) else data
        threads = [dict(t) for t in threads]
        for t in threads:
            t["title"]
    except (ValueError, KeyError, TypeError, OSError) as e:
        print(f"usage error: cannot read threads file: {e}", file=sys.stderr)
        raise SystemExit(1) from e
    verdict = judge_day(threads, pr_states, plan_landed)
    sig = signature(verdict)
    if last and last == sig:
        print(f"quiet: verdict unchanged ({verdict['verdict']}), signature {sig}")
        return 2
    print(render(verdict), end="")
    return 0


def _gh_json(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--threads", required=True)
    ap.add_argument("--last")
    ap.add_argument("--repo", help="owner/name; default from `gh repo view`")
    args = ap.parse_args()
    repo = args.repo or subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    try:
        raw = json.loads(Path(args.threads).read_text())
        threads = raw["threads"] if isinstance(raw, dict) else raw
        numbers = {n for t in threads for n in t.get("prs", [])}
    except (ValueError, KeyError, TypeError, OSError):
        numbers = set()  # run() reports the usage error
    states = {}
    for n in numbers:
        p = _gh_json(f"repos/{repo}/pulls/{n}")
        if p:
            states[n] = {"state": "OPEN" if p["state"] == "open" else "CLOSED", "draft": p["draft"]}
            if p.get("merged"):
                states[n]["state"] = "MERGED"

    def plan_landed(path):
        on_main = _gh_json(f"repos/{repo}/contents/{path}?ref=main") is not None
        return True if on_main else None

    sys.exit(run(args.threads, args.last, states, plan_landed))


if __name__ == "__main__":
    main()
