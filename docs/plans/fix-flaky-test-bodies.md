# Close the unsaved-write race in test bodies

Planned 2026-12-08 (Opus). One PR, test-first. Changes tests and one guard only; no backend code.

## Symptom

`tests/test_campaign/test_homebrew.py::TestTheClusterEndpointsReDeriveEverything::test_existing_ids_are_read_from_the_graph_not_the_payload` failed once on PR 37's CI ("reused 0, expected 1") and passed on the re-run.

## Root cause

The same race PR 36 fixed in fixtures (docs/plans/fix-flaky-overlay-test.md), this time in a test body. The test creates the entity with a bare `table.run(...)`, then calls `_plan_for`, which reads through its own `read_only_session()`. The driver returns from `run` before the write commits, so the second session can miss it. PR 38 already adds `.consume()` to that one line.

## Fix

1. A second check in `tools/guards/guard_fixture_writes.py`: any statement under `tests/` that is a bare Cypher `x.run(...)` whose result is never read fails. Not Cypher: `asyncio.run` and `subprocess.run`, and any `run` whose first argument is a call or a list. The rule is stricter than the race needs (a later read on the same session would wait), because which session the next call uses can't be seen from the source, and `.consume()` costs nothing.
2. Red first: new tests in `tests/test_guards/test_fixture_writes.py`, including "no test file has an unread write", which fails on main with about 227 hits in 24 files.
3. Add `.consume()` to every hit, mechanically. The homebrew line uses PR 38's exact text so the two merge cleanly.
4. Keep the fixture check and its tests; the new check is wider but the old one stays.

## Done when

The guard tests pass, the full backend suite passes against the test Neo4j on 7688, ruff is clean, CI is green.

## Wrong if

A non-Cypher `run` is flagged, or any test's assertions change.

## Design map

Touches no backend area. `tools/guards/` and `tests/` only; docs/design-map.md is unchanged.
