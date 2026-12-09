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
- CI runs `scripts/check_no_weakening.py` on every pull request. It fails on an added skip or xfail in a test, a `noqa` or `eslint-disable` with no reason on the same line, a deleted test file, or a test file with fewer asserts than its base. It checks the diff, so it does not catch a loosened config: that one is still on the reviewer. A deleted test file passes only when Seth's own account (`sapienfuture`) added the `approved-by-seth` label after the PR's latest commit; Claude acts as `sethc333-claude` and never adds labels. The gate runs in `.github/workflows/gate.yml`, so a label change re-runs only the gate.

## Ratchets (shrink-only lists, added 2026-12-08 with the D1 guards PR)

Each is a baseline of today's offenders. A new offender fails, and so does a stale entry (in the baseline but no longer offending), so the number only goes down and a cleanup PR shrinks the file in the same change. A baseline also fails if it holds anything `origin/main`'s copy lacks, or if it is unsorted. Keys carry no line numbers. Python: `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards` rewrites them from a fresh count and refuses while anything is new. Counts below are what `tests/test_guards` measures on the commit that added them; the checks themselves are in `tools/guards/`.

| Measure | Count | Where | How to update (after cleanup) |
|---|---|---|---|
| Python dead code (vulture, CI only) | 125 | `tools/guards/baselines/vulture.json` | `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards -k vulture` |
| Web dead code (Knip, CI only) | 9 | `web/tools/knip/baseline.json` | from `web/`: `KNIP_WRITE_BASELINE=1 node --test scripts/knip.test.mjs` |
| Python complexity over 15 (ruff C901, set on the command line, not in pyproject) | 7 | `tools/guards/baselines/complexity.json` | `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards -k complexity` |
| Python files over 500 code lines | 20 | `tools/guards/baselines/size_files.json` | `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards -k size` |
| Python functions over 80 code lines | 17 | `tools/guards/baselines/size_functions.json` | same |
| Web size and complexity (500 lines per file, 200 per function, complexity 20) | 17 | `web/tools/eslint-ratchet/baseline.json` | from `web/`: `ESLINT_RATCHET_WRITE_BASELINE=1 node --test scripts/eslint-ratchet.test.mjs` |
| Comment share per file (backend/ and scripts/), held at today's value | 135 files | `tools/guards/baselines/comment_share.json` | `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards -k comment` |
| Floor: stubs, bare or empty `except`, `NotImplementedError` outside abstracts, `TODO`, `type: ignore` | 1 stub, 4 empty `except`, 0 bare, 0 NotImplementedError, 0 TODO, 0 type: ignore | `tools/guards/baselines/floor.json` | `GUARDS_WRITE_BASELINE=1 uv run pytest tests/test_guards -k floor` |
| Known-vulnerable package versions (osv-scanner, CI only) | 0 (was 19 held, upgraded 2026-12-08) | `tools/guards/baselines/osv.json` | after an upgrade, delete the fixed lines (the check names them as stale) |
| Design map: area links, two-way pairs, import loops, `shared` files (backend, `tests/test_design`); web layers and loops (`web/scripts/design-map.test.mjs`) | 2 pairs, 5 loops, 1 shared; web 0 loops | `docs/design-map.md` | after a refactor, drop what is gone from the map; `python tools/guards/guard_design_map.py` prints the graph |
| `AGENTS.md` words (`len(text.split())`) | 685 | `tools/guards/guard_docs.py` | cut words; the limit only goes down |
| Guards proven tested by mutation (each one changed in a scratch copy must fail its tests; grow-only list) | 48 guards, 0 survived | `tools/mutation/guards.yaml` (CI job `mutation`, `tests/test_guards/test_mutation_check.py`) | never drop one; when its code is gone, move its name under `retired:` with a reason |

"Code lines" leave out blank lines, comment-only lines and docstring lines. Comment share is (comment-only lines + docstring lines) / non-blank lines, to 3 places: a file may not rise above its baseline, a file with no entry may not exceed 0.25, and an entry whose file fell by 0.02 or more, or is gone, is stale.

Also checked in CI: gitleaks over the whole history (`--redact`, no baseline), osv-scanner over `uv.lock` and `web/package-lock.json` (its findings held by the list above), each shown by a self-test to flag a planted violation first; 80% coverage on changed lines (diff-cover); a pull request that deletes a file it does not list under `## Files deleted`, or that a stale branch drops. The Stop hook runs the fast tier (`tests/test_guards`, not `ci_only`) when any file changed.

## Exceptions

An exception to a rule above or below needs an owner, an expiry date and a reason. `tests/test_guards` fails on a row with no owner, no ISO date, or a date in the past.

| What | Where | Owner | Expires | Reason |
|---|---|---|---|---|

None yet.

## Recounting
Run the four commands in the table from the repo root and compare. Baselines were last counted on 2026-12-08 on the no-weakening gate PR: skips, `noqa` and `eslint-disable` unchanged from 265508f; ruff went from 223 to 0.
