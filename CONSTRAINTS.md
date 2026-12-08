# Constraints: the quality bar

Never weaken a check to get green. These numbers only shrink. Changing a number, up or down, needs Seth's go; lowering one is welcome and goes in the same PR that removes the last instance.

## Baselines (recounted 2026-12-08 with the no-weakening gate PR)

| Measure | Count | How to count |
|---|---|---|
| Test skips and xfails | 5 | `grep -rnE "pytest\.mark\.(skip\|xfail)\|pytest\.skip\(\|pytest\.xfail\(\|skipif" tests backend --include=*.py \| wc -l` |
| `noqa` comments | 42 | `grep -rn "noqa" --include=*.py . \| grep -v "/\.venv/\|node_modules" \| wc -l` |
| `eslint-disable` comments in web/src | 8 | `grep -rn "eslint-disable" web/src \| wc -l` |
| Ruff errors | 0 | `uv run ruff check` (CI fails on any) |
| Ruff per-file ignores | 4 | entries under `[tool.ruff.lint.per-file-ignores]` in pyproject.toml, each dated with its reason |

## Rules
- Never skip, xfail, delete or weaken a test to get green. A skip that exists today is counted above; a new one needs a reason and Seth's go.
- Never add a `noqa` or `eslint-disable` without a written reason on the same line, and never raise the count.
- Never loosen ruff, tsc or eslint configuration (rule selection, ignores, `--max-warnings`) to hide findings.
- Tests marked `corpus` skip in CI because the books are local; they are part of the skip count only where they use an explicit skip call.
- Rules-eval scores in evals/baselines/ do not drop without a stated reason in the PR.
- CI runs `scripts/check_no_weakening.py` on every pull request. It fails on an added skip or xfail in a test, a `noqa` or `eslint-disable` with no reason on the same line, a deleted test file, or a test file with fewer asserts than its base. It checks the diff, so it does not catch a loosened config: that one is still on the reviewer.

## Exceptions

An exception to a rule above or below needs an owner, an expiry date and a reason. `tests/test_guards` fails on a row with no owner, no ISO date, or a date in the past.

| What | Where | Owner | Expires | Reason |
|---|---|---|---|---|

None yet.

## Recounting
Run the four commands in the table from the repo root and compare. Baselines were last counted on 2026-12-08 on the no-weakening gate PR: skips, `noqa` and `eslint-disable` unchanged from 265508f; ruff went from 223 to 0.
