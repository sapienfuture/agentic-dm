"""Checks on two prose files: the CONSTRAINTS.md exceptions table and the AGENTS.md word budget."""

import re
from datetime import date

#: AGENTS.md is read at the start of every session; it holds at today's size, counted
#: with len(text.split()) (685; `wc -w` says 676 because it counts differently).
AGENTS_WORD_LIMIT = 685
COLUMNS = ["What", "Where", "Owner", "Expires", "Reason"]


def budget_problems(text, limit=AGENTS_WORD_LIMIT):
    n = len(text.split())
    if n > limit:
        return [f"AGENTS.md is {n} words; the budget is {limit}. Cut words instead of raising it."]
    return []


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def exception_problems(text, today=None):
    today = today or date.today()
    m = re.search(r"^## Exceptions\s*$(.*?)(?=^## |\Z)", text, re.S | re.M)
    if not m:
        return ["CONSTRAINTS.md has no `## Exceptions` section"]
    rows = [ln for ln in m.group(1).splitlines() if ln.strip().startswith("|")]
    if not rows or _cells(rows[0]) != COLUMNS:
        return [f"Exceptions table header must be: | {' | '.join(COLUMNS)} |"]
    problems = []
    for ln in rows[2:]:  # skip header and separator
        cells = _cells(ln)
        label = cells[0] or ln
        if len(cells) != len(COLUMNS):
            problems.append(f"exception row has {len(cells)} columns, needs {len(COLUMNS)}: {ln}")
            continue
        what, _where, owner, expires, reason = cells
        if not owner:
            problems.append(f"exception '{label}' has no owner")
        if not reason:
            problems.append(f"exception '{label}' has no reason")
        try:
            when = date.fromisoformat(expires)
        except ValueError:
            problems.append(
                f"exception '{label}' needs an ISO expiry date (YYYY-MM-DD), got '{expires}'"
            )
            continue
        if when < today:
            problems.append(
                f"exception '{label}' expired on {expires}: fix the cause or ask Seth to renew it"
            )
    return problems
