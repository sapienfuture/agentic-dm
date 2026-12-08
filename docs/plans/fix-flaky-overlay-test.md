# Fix the flaky overlay characterization test

Planned 2026-12-08 (Opus). One PR, test-first. Changes tests and one new guard only; no backend code.

## Symptom

`tests/test_campaign/test_overlay_characterization.py::test_answer_names_are_unchanged` failed once on PR 28's CI (a docs-only PR) and passed on the re-run. The campaign call to `names_in` missed the canon entity Vrakanth; the no-campaign call one line later found it.

## Root cause

`session.run(...)` in the Neo4j driver is lazy. It returns once the statement is sent, before the database commits it. A later `run` on the same session waits, but `CampaignRetriever` opens its own session. The `with_a_skip` fixture's last statement, the one that creates Vrakanth, was a bare `run` right before `yield`, so the test's first read could reach the graph before that write landed. The second read, a moment later, saw it.

Proof, against the test Neo4j on 7688: a bare `run` followed by a read from a second session misses the write 49 times in 500; the same with `.consume()` misses 0 in 500. The test file alone failed 5 times in 135 local runs before the fix, and 0 in 80 after.

## Fix

1. End the write with `.consume()` so it is committed before the fixture hands over.
2. Five other fixtures end their setup the same way (`tests/conftest.py::graph`, `test_store.py::book` and `::chained`, `test_homebrew.py::with_canon`, `test_campaign_prose_is_not_the_book.py::table`). Same one-word fix.
3. A guard, `tools/guards/guard_fixture_writes.py`, with its tests in `tests/test_guards/test_fixture_writes.py`: it fails when a fixture's last statement before `yield` or `return` is a bare `run`, including one that ends a loop or branch. A `with` block does not count, because closing the session consumes the result. It runs in CI's guards job with the rest of `tests/test_guards`.

## Out of scope (parked)

Test bodies that write with a bare `run` and then call code that opens its own session have the same latent race. None has flaked; sweeping them is a separate cleanup.

## Design map

Touches no backend area. `tools/guards/` and `tests/` only; docs/design-map.md is unchanged.
