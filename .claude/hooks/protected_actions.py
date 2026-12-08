#!/usr/bin/env python3
"""PreToolUse hook for Bash: refuse commands this repo never wants an agent to run.

Reads the hook payload (JSON) on stdin. Exit 2 with a reason on stderr blocks
the call; exit 0 allows it. `check(command)` is the testable core.

Blocked: reading .env files or service-account / firebase-adminsdk JSON, pushing
to main/master, force-pushing, turning on auto-merge, adding PR labels, a merge
not pinned to a full 40-character commit (`gh api .../pulls/N/merge` without
`sha=`, `gh pr merge` without `--match-head-commit`), `git add` of anything
under data/, and `ingest_canon` without --estimate unless the environment
variable DM_COST_OK is already set. This hook only READS
DM_COST_OK; it never sets it. Seth sets it after approving a cost card.
"""

import json
import os
import re
import shlex
import sys

ENV_FILE = re.compile(
    r"(?:^|[\s/'\"=<])\.env(?:\.(?!(?:example|sample|template)(?:$|[\s'\";|&)]))[\w.-]+)?(?=$|[\s'\";|&)])"
)
SECRET_JSON = re.compile(r"service[-_]?account|firebase-adminsdk", re.I)
SEGMENT_SPLIT = re.compile(r"&&|\|\||[;|\n]")
FORCE_FLAGS = {"-f", "--force", "--force-with-lease", "--force-if-includes"}
LABEL_FLAGS = {"--add-label", "--label", "-l"}
DATA_PATH = re.compile(r"^(?:\./)?(?:.*/)?data(?:/|$)")
MERGE_PATH = re.compile(r"(?:^|/)pulls/[^/\s?#]+/merge/?(?:[?#].*)?$")
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field", "--input")


def _tokens(segment):
    try:
        return shlex.split(segment)
    except ValueError:
        return segment.split()


def _strip_prefix(tokens):
    """Drop leading VAR=value words."""
    while tokens and re.match(r"^\w+=", tokens[0]):
        tokens = tokens[1:]
    return tokens


def _check_push(tokens):
    args = tokens[tokens.index("push") + 1 :]
    for a in args:
        if a in FORCE_FLAGS or a.startswith("--force"):
            return "force-push is not allowed"
        if a.startswith("+"):
            return "force-push (+refspec) is not allowed"
        if a.startswith("-"):
            continue
        dest = a.split(":")[-1]
        if dest.removeprefix("refs/heads/") in ("main", "master"):
            return "pushing to main is not allowed; push a branch and open a draft PR"
    return None


def _is_tool(token, name):
    return token == name or token.endswith("/" + name)


def _method(tokens):
    """The HTTP method a gh api or curl call uses: an explicit one, else POST with fields."""
    for i, t in enumerate(tokens):
        if t in ("-X", "--method", "--request") and i + 1 < len(tokens):
            return tokens[i + 1].upper()
        if t.startswith(("--method=", "--request=")):
            return t.split("=", 1)[1].upper()
        if t.startswith("-X") and len(t) > 2:
            return t[2:].upper()
    if any(t.startswith(FIELD_FLAGS + ("-d", "--data")) for t in tokens):
        return "POST"
    return "GET"


def _merge_unpinned(tokens):
    """True for a write to /pulls/N/merge, by gh or curl, not pinned to one full sha."""
    paths = [t for t in tokens if MERGE_PATH.search(t)]
    if not paths or not any(_is_tool(t, "gh") or _is_tool(t, "curl") for t in tokens):
        return False
    if _method(tokens) == "GET":
        return False
    if any(_is_tool(t, "curl") for t in tokens) or any("?" in p or "$" in p for p in paths):
        return True
    fields = [tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t in FIELD_FLAGS]
    fields += [t.split("=", 1)[1] for t in tokens if t.startswith(("--field=", "--raw-field="))]
    shas = [f[4:] for f in fields if f.startswith("sha=")]
    return len(shas) != 1 or not FULL_SHA.match(shas[0])


def _gh_pr_merge_unpinned(tokens):
    pairs = list(zip(tokens, tokens[1:]))
    if ("pr", "merge") not in pairs or not any(_is_tool(t, "gh") for t in tokens):
        return False
    pins = [tokens[i + 1] for i, t in enumerate(tokens[:-1]) if t == "--match-head-commit"]
    pins += [t.split("=", 1)[1] for t in tokens if t.startswith("--match-head-commit=")]
    return len(pins) != 1 or not FULL_SHA.match(pins[0])


def _unpinned_merge(command, depth=0):
    """Any route to a merge that is not pinned to one full 40-character commit."""
    if "mergePullRequest" in command:
        return True
    for segment in SEGMENT_SPLIT.split(command):
        tokens = _strip_prefix(_tokens(segment.strip()))
        if _merge_unpinned(tokens) or _gh_pr_merge_unpinned(tokens):
            return True
        # `bash -c '...'`, `sh -c "..."`: check the quoted command too.
        inner = [t for t in tokens if " " in t and ("gh" in t or "curl" in t)]
        if depth < 2 and any(_unpinned_merge(t, depth + 1) for t in inner):
            return True
    return False


def check(command):
    """Return a reason string if the command must be blocked, else None."""
    if ENV_FILE.search(command):
        return "reading .env files is not allowed"
    if SECRET_JSON.search(command):
        return "service-account / firebase-adminsdk credentials are off limits"
    if "auto_merge" in command:
        return "turning on auto-merge is not allowed"
    if _unpinned_merge(command):
        return (
            "a merge must be pinned to the full 40-character commit Seth approved "
            "(gh api -X PUT .../pulls/N/merge -f sha=<sha>, gh pr merge --match-head-commit <sha>)"
        )

    for segment in SEGMENT_SPLIT.split(command):
        tokens = _strip_prefix(_tokens(segment.strip()))
        if not tokens:
            continue
        # `git -C dir push ...` and plain `git push ...`
        if tokens[0] == "git" and "push" in tokens:
            reason = _check_push(tokens)
            if reason:
                return reason
        if tokens[0] == "git" and "add" in tokens:
            for a in tokens[tokens.index("add") + 1 :]:
                if not a.startswith("-") and DATA_PATH.match(a):
                    return "git add of data/ is not allowed (the fork is public)"
        if tokens[0] == "gh":
            if "--auto" in tokens:
                return "turning on auto-merge is not allowed"
            if any(t in LABEL_FLAGS or t.startswith(("--add-label=", "--label=")) for t in tokens):
                return "adding PR labels is not allowed"
            if tokens[1:2] == ["label"] or re.search(r"/labels\b", segment):
                return "adding PR labels is not allowed"
        if "ingest_canon" in segment and "--estimate" not in tokens:
            if not os.environ.get("DM_COST_OK"):
                return (
                    "ingest_canon without --estimate can run a paid pass over a whole book. "
                    "Run it with --estimate first and show Seth the cost card; "
                    "he sets DM_COST_OK after approving."
                )
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    if payload.get("tool_name") != "Bash":
        return 0
    reason = check(payload.get("tool_input", {}).get("command", "") or "")
    if reason:
        print(f"Blocked by .claude/hooks/protected_actions.py: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
