# Hot files

Related: [Merge desk plan](plans/merge-desk.md), [dm-land](../.claude/skills/dm-land/SKILL.md)

Files where parallel PRs collide and break main even when each passed alone. Before starting two pieces in parallel, the coordinator checks this list: two pieces never edit one hot file at once. The merge desk's trial branch catches the rest (tonight's break shared no file), so this list orders work, not landing.

Add a file when a landing breaks main there. Remove one when it is split up.

| File | Why it's hot |
| --- | --- |
| `AGENTS.md` | read by every session; held to a word budget (`tools/guards/guard_docs.py`), so two edits collide on the count |
| `.github/workflows/ci.yml` | every CI change lands here; jobs share triggers and concurrency |
| `.claude/settings.json` | the harness itself; one harness PR at a time |
| `backend/system/` (guarded by `tests/test_design/test_system_terms.py`) | the one place game-system terms may live; new code elsewhere that names one breaks main (2026-12-08, PR 44 after PR 38) |
| `web/src/lib/api.ts` | every web feature adds its calls here |
