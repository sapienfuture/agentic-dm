# Plan: upgrade the 19 held vulnerable package versions

Owner thread: "Upgrade vulnerable dependencies in fork". Planner: Opus. Date: 2026-12-08.

## Goal
Every package version on PR 6's held list (tools/guards/baselines/osv.json) moves to a fixed version, the list shrinks to empty in the same PR, and nothing the app or tests do changes.

## Start from
- The raw scanner data, not the chat summary: osv-scanner's held list (19 keys) cross-checked against npm audit on web/package-lock.json and PyPI's per-version advisory data (osv.dev itself is blocked from this cloud session; CI runs the real scan).
- The lockfiles uv.lock and web/package-lock.json, and the manifests pyproject.toml and web/package.json.

## Target versions (checked 2026-12-08)
| Package | Now | Target | Kind | Notes |
|---|---|---|---|---|
| next | 16.3.1 | 16.5.1 | direct, minor | 4 criticals; fixed from 16.4.5 |
| vitest (+ @vitest/mocker, tinypool) | 3.2.7 | 5.1.2 | direct dev, MAJOR | Seth chose 5 (newest) over 4.1.12 |
| vite | 7.3.6 | latest 7.x | transitive dev | fixed after 7.3.6 |
| sharp | 0.35.3 | 0.35.5+ | via next | comes with the next bump |
| ws, zod, js-yaml, minimatch, brace-expansion (1.x, 5.x), cross-spawn, source-map-js | various | patched in range | transitive | npm audit fix within semver, or overrides if a parent pins |
| mcp | 1.29.1 | 1.30.0+ (<2) | direct | AGENTS.md: stays below 2.0 |
| pyjwt | 2.13.0 | 2.15.1 | via mcp | 2.14 leaves two advisories; 2.15.1 has none |
| urllib3 | 2.7.0 | 2.8.0 | transitive | |
| certifi | 2026.7.22 | 2026.11.20 | transitive | |
| setuptools | 84.0.0 | 84.2.1 | build/transitive | |

## Method (test-first)
1. Branch from main (PR 6, which added osv.json, merged 2026-12-08); draft PR against main.
2. Red: commit the lockfile bumps first with the list untouched. The osv guard fails on stale entries; that failing run is the red proof, pasted into the PR.
3. Python: `uv lock --upgrade-package` for mcp, pyjwt, urllib3, certifi, setuptools only; raise the mcp floor in pyproject to >=1.30.0,<2.
4. Web: pin next 16.5.1; vitest 5.1.2 (and matching @vitest packages); `npm audit fix` without --force for the transitive ones; overrides only where a parent pins a bad version. Fix any vitest 5 config or API breaks in tests without weakening any test.
5. Green: delete every fixed key from osv.json; CI's osv guard passes with an empty or smaller list.
6. Checks: uv run pytest (test Neo4j on 7688), ruff, tsc, eslint, vitest run, next build. Paste the local runs into the PR.
7. No rules eval: retrieval, rules lookup and the DM agent don't change. If mcp 1.30 changes behavior in the D&D Beyond harvest path, stop and report.

## Done when
- CI green including "security — secrets and known-vulnerable packages", with osv.json holding no fixed keys.
- npm audit shows no criticals or highs from the 19; PyPI lists no advisories for the new Python versions.
- Full backend and web suites pass with the same test counts as before (none skipped, removed or loosened).

## Wrong if
- Any test count drops, a test is skipped or loosened, or next build fails.
- A new vulnerable version appears (the guard fails on new keys).
- mcp reaches 2.x.

## Not included (Parked)
- typescript-eslint moderate advisories that npm audit reports but osv-scanner does not list.
- Automatic dependency updates (Dependabot or Renovate).
- mcp 2.x migration.

## Locked decisions (Seth, 2026-12-08)
- One PR for all 19, from main; vitest 5.1.2; mcp stays below 2.0.
- Plan doc: https://claude.ai/artifact/X9cmcRbHvzjaiY3zBWbJmx

## Needs Seth's go
- The merge. Nothing else is protected: no paid runs, no deploys, no data.
