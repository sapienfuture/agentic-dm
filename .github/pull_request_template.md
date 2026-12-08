<!-- Plain English first: what a reader needs to decide whether to merge. -->

## What changed
<!-- One short paragraph on the behavior, then the pieces. Name the issue or plan it comes from. -->

## How it was verified
<!-- The behavior test that failed before this change and passes after it. For a bug fix, paste the red run. -->

## Local test run
<!-- Summary line and the commit it ran on, e.g. "2,883 passed, 46 skipped at abc1234".
     Backend: `uv run pytest -q` against the test Neo4j (port 7688), `check_invariants`, `ruff check`.
     Web: `npx tsc --noEmit`, `npx eslint src --max-warnings 0`, `npx vitest run`. -->

## Rules eval
<!-- When retrieval, rules lookup or the DM agent changed: paste
     `uv run python -m backend.scripts.eval_retrieval --compare` before and after, and give a reason for any drop.
     Otherwise write "Not affected." -->

## Waiting on a go
<!-- Anything that needs Seth's OK before or after merge: a paid run and its estimate, a deploy, a data delete,
     a CONSTRAINTS.md number going up. "None" if nothing. -->

## Follow-ups
<!-- Work found and not done here, each with where it is tracked. -->

## Files deleted
<!-- Every file this PR deletes, one per line in backticks, e.g. "- `backend/old.py`: why".
     CI (tools/guards/check_pr_scope.py) fails a deletion not listed here, and fails a file
     your branch lacks that main has (a stale branch). Write "None" if nothing is deleted. -->

## Risk and rollback
<!-- What could break, who would notice, and how to undo it (usually: revert this PR). -->
