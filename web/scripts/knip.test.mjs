/**
 * Dead-code check for web/. Runs Knip from its own folder, tools/knip/ (its own
 * package.json and lockfile, so the app's package.json never changes), and
 * compares what it finds with tools/knip/baseline.json.
 *
 *   - A new unused file, export, type or package fails.
 *   - A baseline item Knip no longer reports also fails: the baseline only shrinks.
 *
 * After deleting dead code, shrink the baseline with (from web/):
 *   KNIP_WRITE_BASELINE=1 node --test scripts/knip.test.mjs
 * That refuses to write while there is anything new to report. It also creates
 * the file when it is missing.
 *
 * Tool installed from its lockfile on first use: `npm ci --prefix tools/knip`.
 * The app's own node_modules must be installed too (CI runs `npm ci` first).
 *
 * Counted: unused files, exports, types and packages. Not counted: unlisted or
 * unresolved imports and duplicate exports (other checks cover those).
 * The baseline must be sorted with no repeats, and never hold anything the
 * baseline on origin/main does not (a hand edit cannot grow it).
 */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { after, before, describe, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const toolDir = join(root, 'tools', 'knip');
const configPath = join(toolDir, 'knip.json');
const baselinePath = join(toolDir, 'baseline.json');
const knipBin = join(toolDir, 'node_modules', 'knip', 'bin', 'knip.js');
const pinnedVersion = JSON.parse(readFileSync(join(toolDir, 'package.json'), 'utf8')).devDependencies.knip;

function installedVersion() {
  try {
    return JSON.parse(readFileSync(join(toolDir, 'node_modules', 'knip', 'package.json'), 'utf8')).version;
  } catch {
    return null;
  }
}

function ensureKnipInstalled() {
  if (existsSync(knipBin) && installedVersion() === pinnedVersion) return;
  const r = spawnSync('npm', ['ci', '--prefix', toolDir, '--no-audit', '--no-fund'], {
    cwd: root,
    encoding: 'utf8',
    shell: process.platform === 'win32',
  });
  assert.equal(r.status, 0, `npm ci --prefix tools/knip failed:\n${r.stdout}\n${r.stderr}`);
  assert.ok(existsSync(knipBin), 'tools/knip installed but has no knip binary');
}

/** Run Knip in `cwd` with the shared config; return a sorted list of finding keys. */
function findings(cwd) {
  const r = spawnSync(process.execPath, [knipBin, '-c', configPath, '--directory', cwd, '--reporter', 'json', '--no-progress'], {
    cwd,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  // Knip exits 1 when it reports anything; 2 or more is a real failure.
  assert.ok(r.status === 0 || r.status === 1, `knip failed (exit ${r.status}):\n${r.stderr}\n${r.stdout.slice(0, 2000)}`);
  const report = JSON.parse(r.stdout);
  const keys = new Set();
  for (const issue of report.issues ?? []) {
    for (const f of issue.files ?? []) keys.add(`file ${f.name}`);
    for (const kind of ['exports', 'types']) {
      for (const e of issue[kind] ?? []) keys.add(`${kind === 'types' ? 'type' : 'export'} ${issue.file} ${e.name}`);
    }
    for (const kind of ['dependencies', 'devDependencies']) {
      for (const d of issue[kind] ?? []) keys.add(`package ${issue.file} ${d.name}`);
    }
  }
  return [...keys].sort();
}

/** Compare a run with the baseline. `added` are new findings, `gone` are baseline items no longer reported. */
function compare(current, baseline) {
  const base = new Set(baseline);
  const now = new Set(current);
  return { added: current.filter((k) => !base.has(k)), gone: baseline.filter((k) => !now.has(k)) };
}

function fixture(files) {
  const dir = mkdtempSync(join(tmpdir(), 'knip-fixture-'));
  for (const [rel, body] of Object.entries(files)) {
    const p = join(dir, rel);
    mkdirSync(dirname(p), { recursive: true });
    writeFileSync(p, body);
  }
  return dir;
}

const PKG = JSON.stringify({ name: 'fixture', private: true, dependencies: {} });
const dirs = [];
const make = (files) => {
  const d = fixture({ 'package.json': PKG, ...files });
  dirs.push(d);
  return d;
};

before(ensureKnipInstalled);
after(() => {
  for (const d of dirs) rmSync(d, { recursive: true, force: true });
});

describe('knip check: the shared config on small fixtures', () => {
  test('a planted unused file fails (is reported)', () => {
    const dir = make({
      'src/app/page.tsx': 'export default function Home() { return null; }\n',
      'src/lib/orphan.ts': 'export const orphan = 1;\n',
    });
    assert.ok(findings(dir).includes('file src/lib/orphan.ts'));
  });

  test('a planted unused export fails (is reported)', () => {
    const dir = make({
      'src/app/page.tsx': "import { used } from '../lib/helper';\nexport default function Home() { return used; }\n",
      'src/lib/helper.ts': 'export const used = 1;\nexport const unusedThing = 2;\n',
    });
    const f = findings(dir);
    assert.ok(f.includes('export src/lib/helper.ts unusedThing'));
    assert.ok(!f.includes('export src/lib/helper.ts used'));
  });

  test('a planted unused package fails (is reported)', () => {
    const dir = make({
      'package.json': JSON.stringify({ name: 'fixture', private: true, dependencies: { 'left-pad': '1.3.0' } }),
      'src/app/page.tsx': 'export default function Home() { return null; }\n',
    });
    assert.ok(findings(dir).includes('package package.json left-pad'));
  });

  test('a real screen and what it imports pass', () => {
    const dir = make({
      'src/app/page.tsx': "import { used } from '../lib/helper';\nexport default function Home() { return used; }\n",
      'src/app/layout.tsx': 'export default function Layout() { return null; }\n',
      'src/lib/helper.ts': 'export const used = 1;\n',
    });
    assert.deepEqual(findings(dir), []);
  });
});

describe('knip check: baseline comparison', () => {
  test('compare reports new findings and vanished baseline items', () => {
    const r = compare(['a', 'b'], ['b', 'c']);
    assert.deepEqual(r, { added: ['a'], gone: ['c'] });
  });

  test('identical lists compare clean', () => {
    assert.deepEqual(compare(['a'], ['a']), { added: [], gone: [] });
  });
});

describe('knip check: this repository', () => {
  test('findings match tools/knip/baseline.json exactly (shrink-only)', () => {
    assert.ok(existsSync(join(root, 'node_modules')), "run `npm ci` in web/ first: Knip needs the app's packages");
    const started = Date.now();
    const current = findings(root);
    const seconds = ((Date.now() - started) / 1000).toFixed(1);
    console.log(`knip run time: ${seconds}s, ${current.length} findings`);

    if (process.env.KNIP_WRITE_BASELINE === '1') {
      const old = existsSync(baselinePath) ? JSON.parse(readFileSync(baselinePath, 'utf8')) : null;
      const { added } = compare(current, old ?? current);
      assert.deepEqual(added, [], 'refusing to write the baseline: there are new findings. Delete the dead code instead.');
      writeFileSync(baselinePath, `${JSON.stringify(current, null, 2)}\n`);
      return;
    }

    assert.ok(existsSync(baselinePath), 'tools/knip/baseline.json is missing');
    const baseline = JSON.parse(readFileSync(baselinePath, 'utf8'));
    assert.deepEqual(baseline, [...new Set(baseline)].sort(), 'baseline.json must be sorted with no repeated lines');
    const onMain = spawnSync('git', ['show', 'origin/main:tools/knip/baseline.json'], { cwd: root, encoding: 'utf8' });
    if (onMain.status === 0) {
      const grown = compare(baseline, JSON.parse(onMain.stdout)).added;
      assert.deepEqual(grown, [], 'baseline.json grew against origin/main. It can only shrink:\n' + grown.join('\n'));
    }
    const { added, gone } = compare(current, baseline);
    assert.deepEqual(
      added,
      [],
      'New dead code. Delete it, or use it. (Never add to the baseline.)\n' + added.join('\n'),
    );
    assert.deepEqual(
      gone,
      [],
      'These baseline items are no longer reported. Shrink the baseline: KNIP_WRITE_BASELINE=1 node --test scripts/knip.test.mjs\n' +
        gone.join('\n'),
    );
  });
});
