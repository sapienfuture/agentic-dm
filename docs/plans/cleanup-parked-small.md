# Small parked cleanups beside milestone 2

Planned 2026-12-08 (Opus). One PR, built test-first. Runs beside milestone 2 and changes no file in the milestone 2 plan's Files list except two separate sections of `docs/design-map.md` and `pyproject.toml` (see Overlap).

## Goal

Clear two items off the Parked list without changing anything the app writes, sends or shows.

## Scope

### 1. String enums become `StrEnum`

Six classes across three files subclass `(str, Enum)`, and ruff's UP042 is silenced for those files:

- `backend/graph/schema.py`: `EntityType`, `LocationSubtype`, `RelationshipType`, `Layer`
- `backend/transcript/models.py`: `SpeakerRole`
- `backend/agents/conversation.py`: `MessageRole`

The one behavior difference: `str(member)` and `f"{member}"` give `"EntityType.NPC"` on `(str, Enum)` (Python 3.12) and `"npc"` on `StrEnum`. Equality, hashing, `.value`, JSON, Pydantic and Neo4j parameters are the same.

Method:

1. Red test first, `tests/test_graph/test_enum_serialization.py` (no Neo4j needed). For every member of all six classes it pins `str(m) == m.value`, `f"{m}" == m.value`, `json.dumps(m) == json.dumps(m.value)`, and a Pydantic round trip where a model field uses the enum. The `str`/f-string lines fail today; the rest pass and guard the switch.
2. Sweep every place a member can reach a string without `.value`: f-strings, `str()`, `%`/`format`, `"".join`, logging, Cypher built by string (for example `scripts/push_graph.py`, `campaign/homebrew.py:744`, `scripts/review_queue.py`, `canon/grade.py`). For each, decide whether it gets a member or a plain string. If any output today really depends on the `"Class.MEMBER"` form, stop and report it instead of changing it.
3. Switch the six classes to `StrEnum`, delete the three UP042 lines and their comment in `pyproject.toml`.
4. Run the full backend suite against the test Neo4j (7688) and compare with main.

### 2. The design map's two-way pair note says what actually undoes it

`docs/design-map.md` still says the `access campaign` pair is "undone by one access gate (D4c)". D4c merged and the pair stands. The two links today are:

- `access -> campaign`: `player/reader.py` imports `campaign.roles`, `campaign.access` (both inside the access area) and, inside `reveal`, `campaign.sessions` for the current session.
- `campaign -> access`: `campaign/maps.py` `reveal` imports `player.reader` to write the grant when a pin turns face-up.

Rewrite the note to name the real next step: move the grant out of `maps.reveal` into its caller (`api/routes/table.py`, which is a composition root), so `campaign` stops importing `player`. Say that this waits for milestone 2 because `table.py` is in its Files list. Text only; `tests/test_design/test_design_map.py` must still pass.

## Not included

- **Inert campaign fields on `Passage` and `Retrieval`** (`origin`, `chain_status`, `rode_with`). They are not dead: `campaign/overlay.py` writes them and `agents/canon_context.py` reads them for the DM prompt and the lab payload. Removing them means a campaign-side passage type and edits to `canon_context.py`, which milestone 2 PR 1 rewrites. Re-parked until milestone 2 PR 2 merges.
- Moving the grant out of `maps.reveal` (the real fix for the pair): touches `api/routes/table.py`, a milestone 2 file.

## Done when

- The new serialization test failed on main (red run pasted in the PR) and passes on the branch.
- `pyproject.toml` has no UP042 entry and `uv run ruff check` is clean.
- The full backend suite on the branch has the same pass count as main plus the new tests, and CI is green.
- `test_design_map` passes with the rewritten note.

## Wrong if

- Any snapshot, Cypher string, API payload or prompt text changes, other than a place where a member's `"Class.MEMBER"` text was leaking and now reads as its value (each such place is named in the PR).

## Overlap with milestone 2

`pyproject.toml` (ruff ignores here, dependencies there) and `docs/design-map.md` (pair note here, new `model` area there) are in both plans, in different sections, so git merges them without conflict. No other shared file.

## Design map

No area, link, pair or loop changes. Only the `access campaign` pair's note text changes. Guarded by `tests/test_design/test_design_map.py`.

## Needs Seth's go

None beyond Build now. No paid runs, no data, no deploys.
