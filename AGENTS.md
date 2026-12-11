This is agentic-dm: a FastAPI + Neo4j backend (`backend/`) and a Next.js app (`web/`) that runs a D&D game from Seth's own books. Each rule names what enforces it: [CI] = .github/workflows/ci.yml; [stop] = the Stop hook; [hook] = .claude/hooks/protected-actions.py or .claude/settings.json; [test] = a named test; [rule] = unchecked, follow it. The roadmap is docs/plans/roadmap.md.

## Trust the code, not the README
README.md and PLAN.md lag the code. Before relying on a feature, find it in code. [rule]

## Commands
Backend: `uv sync --all-extras --dev` · `docker compose up -d neo4j-test` · `uv run python -m backend.scripts.apply_schema` · `uv run pytest -q` · `uv run python -m backend.scripts.check_invariants` · `uv run ruff check`.
Web (in web/): `npm ci` · `npx tsc --noEmit` · `npx eslint src --max-warnings 0` · `npx vitest run` · `npx next build`.
Locally run ruff, tsc, lint and your tests; CI's full suite gates. [stop, CI]

## Tests
- Test-first: a behavior test that fails before the change. A bug fix shows the red run in the PR. [rule]
- Backend tests use a real Neo4j, never mocks, at bolt://localhost:7688. Never point tests at the development database (7687) with Seth's campaigns and books. [test: tests/conftest.py]
- Never skip, xfail, delete or weaken a test, or add a noqa or eslint-disable without a reason, to get green. CONSTRAINTS.md lists the baselines. [CI]
- `corpus` tests need the harvested books and skip in CI; run them locally for canon or rules code. [rule]

## Rules answers stay exact
- A quoted passage is a verbatim slice of section text (backend/canon/passage.py), never model prose. [test]
- When retrieval, rules lookup or the DM agent changes, run `uv run python -m backend.scripts.eval_retrieval --compare` against the latest baseline in evals/baselines/ and paste before and after into the PR. A drop needs a stated reason. [rule: rules-eval-check skill]
- Eval gold is section ids, never book text. [rule]

## Game systems
Game-system specifics (rule books, sheet fields, conditions, dice) live in one module per system; a campaign names its system. 13th Age 2e comes first, D&D 5e second; add no others. Don't hard-code systems elsewhere. [rule]

## AI providers
The DM agent moves to Claude (roadmap milestone 2). Model names come from settings in backend/core/config.py, never inline in code. Look up current model ids; never answer from memory. [rule]

## Protected actions
An explicit instruction covers only what it names. If Seth is away, finish what isn't blocked, note what waits on a go, and stop.
- Public repo: never commit data/, D&D Beyond harvests, book text, session transcripts or recordings, .env files or keys. [hook, planned; .gitignore covers data/ and .env]
- Secrets: never read .env. If a live key turns up, stop and tell Seth. [hook]
- Paid runs: any model run over a whole book or corpus (ingest_canon, extract_canon, a paid eval) runs its estimate first (`--estimate` on ingest_canon; scripts without one get one before their first paid run) and waits for Seth's go on cost. [hook, planned]
- Git: never push to main, force-push, rewrite main's history, or change branch protection. [hook]
- Merging: the desk only (dm-land), on Seth's tap at that commit, trial CI green, pinned. Never auto-merge or label. [hook]
- Deploys: no Railway or other cloud deploy, and no change to sign-in or access code paths shipping, without Seth's go. [rule]
- Data: never delete campaign or canon data in the development Neo4j without Seth's go. [rule]
- Dependencies: package changes go through a PR. `mcp` stays below 2.0 until its migration is planned. [rule]

## How work flows
Planning: /dm-deeper-prompt, /dm-office-hours, /dm-interview-me. Building: /work-issue with test-driven-development. Review: doubt-driven-development (the skeptic agent) for rules quoting, the DM agent, player visibility (backend/player/), access, and protected actions. Proof: rules-eval-check. Screens: dm-design-review. Opus plans and takes judgment-heavy builds; Sonnet the rest. Plans need a `## Design map`; docs/design-map.md owns area links. Codex: `.agents/codex.md`. [rule; links: tests/test_design]

## Talking to Seth
Plain English, no code, lead with the result. Every question is a decision card with your pick. Start each reply with the skill in use or "No skill". [rule]
