# Plan: hand-typed monsters survive reader re-runs

Related: [13th Age monsters](13th-age-monsters.md), [Design map](../design-map.md)

2026-12-09. Goal: Seth types the bestiary reader's misses once, in a local file, and every later run of `read_bestiary.py` keeps them in the cache.

Deeper prompt: ran (automatic). Planned on Opus. Seth chose this helper by card, 2026-12-08 22:33 UTC. Build waits for his "Build now".

## Chosen approach and why

Seth chose this on the card: a separate hand file, merged on every run.

- **The hand file** is `data/13th-age-2e/monsters-by-hand.json`. It is gitignored because `data/*` already is. It holds `{"monsters": [...]}` in the `Monster.to_dict` shape. The reader never writes it.
- **The rules code goes in a new `backend/system/thirteenth_age_bestiary_by_hand.py`**, because the template's keys (`ac`, `pd`, `md`) are 13th Age terms. `test_system_terms` allows those only under `backend/system/`. The module has three functions:
  - `template() -> dict`: one invented placeholder monster ("Example Foe", level 1, one attack).
  - `load_by_hand(path) -> list[Monster]`: runs each entry through `Monster.from_dict`. It gathers every failure as "<name or entry N>: <error>" and raises once with all of them. A missing file gives `[]`.
  - `merge(read, by_hand) -> list[Monster]`: a hand entry replaces a read entry of the same name. Names the book didn't give are added after the read ones.
- **`read_bestiary.py` stays the composition root.** `run()` gains `by_hand: Path = BY_HAND_PATH`. It loads and checks the hand file before it writes anything, so a bad entry leaves the old cache alone and exits 2 with the names. It merges, then drops the typed names from both `misses` and `needs_check`. The report adds a "Typed by hand: N" line. `--template` prints `json.dumps(template())` and exits, so the `pdf` argument becomes optional.

Rejected: editing `monsters.json` by hand (the next run overwrites it). Building the template inside the script (it would trip `test_system_terms`).

## Done when

- Tests are written first and fail first. They use only invented monsters, in `tests/test_system/test_bestiary_by_hand.py` and `tests/test_scripts/test_read_bestiary.py`. They check:
  - The template round-trips through `from_dict`.
  - Bad entries are named in the error.
  - A hand entry overrides a read one by name.
  - Hand typing "Quiet Statue" clears it from `misses`.
  - A bad hand file leaves the cache untouched.
  - `--template` works without a PDF.
  - The hand path is gitignored.
- `test_system_terms`, the size and complexity ratchets and ruff are all green. `KNOWN` stays empty and no baseline is raised.

## Wrong if

- A re-run loses or changes a hand-typed monster.
- A bad entry is skipped without a word, or the error doesn't name which entry.
- Any book text reaches git, a test or the template.

## Steps that need Seth's go

- None are paid. Merging needs his word with CI green.
- Typing the 9 misses is Seth's own local work, and it stays out of git.

## Design map

- N8 game system: `system` gains `thirteenth_age_bestiary_by_hand`. It imports only `thirteenth_age_monsters`.
- `scripts` is a composition root, so its new import isn't counted.
- No new link.

## Files

- `backend/system/thirteenth_age_bestiary_by_hand.py`
- `backend/scripts/read_bestiary.py`
- `tests/test_system/test_bestiary_by_hand.py`
- `tests/test_scripts/test_read_bestiary.py`
- `docs/design-map.md` (the N8 row text)

## Assumptions

- Hand entries match read ones by exact name. A typo doesn't remove the miss, and the report keeps showing it.
- The template is printed to stdout and never written to the hand file, so Seth's file is never overwritten.
- The script is 130 lines today. The change adds about 25, well under the 500-line file limit and the 80-line function limit.
