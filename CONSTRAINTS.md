# Constraints: the quality bar

Never weaken a check to get green. These numbers only shrink. Changing a number, up or down, needs Seth's go; lowering one is welcome and goes in the same PR that removes the last instance.

## Baselines (counted at 265508f)

| Measure | Count | How to count |
|---|---|---|
| Test skips and xfails | 5 | `grep -rnE "pytest\.mark\.(skip\|xfail)\|pytest\.skip\(\|pytest\.xfail\(\|skipif" tests backend --include=*.py \| wc -l` |
| `noqa` comments | 42 | `grep -rn "noqa" --include=*.py . \| grep -v "/\.venv/\|node_modules" \| wc -l` |
| `eslint-disable` comments in web/src | 8 | `grep -rn "eslint-disable" web/src \| wc -l` |
| Ruff errors | 223 | `uv run ruff check` (169 auto-fixable) |

## Rules
- Never skip, xfail, delete or weaken a test to get green. A skip that exists today is counted above; a new one needs a reason and Seth's go.
- Never add a `noqa` or `eslint-disable` without a written reason on the same line, and never raise the count.
- Never loosen ruff, tsc or eslint configuration (rule selection, ignores, `--max-warnings`) to hide findings.
- Tests marked `corpus` skip in CI because the books are local; they are part of the skip count only where they use an explicit skip call.
- Rules-eval scores in evals/baselines/ do not drop without a stated reason in the PR.
- The no-weakening CI gate that enforces these counts is planned (PR B); until then they are checked by hand in each PR.

## Recounting
Run the four commands in the table from the repo root and compare. Baselines were last counted on 2026-12-08 at 265508f plus this PR (docs only, so counts are unchanged).
