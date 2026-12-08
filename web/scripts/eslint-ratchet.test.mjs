/**
 * Size and complexity ratchet for web/src: a file over 500 code lines, a function over 200,
 * complexity over 20. Runs eslint with eslint.ratchet.config.mjs (a separate run; the app's
 * lint config and `--max-warnings 0` are untouched) and compares the offenders with
 * tools/eslint-ratchet/baseline.json.
 *
 *   - A new offender fails.
 *   - A baseline entry that no longer offends also fails: the baseline only shrinks.
 *
 * After cleaning one up, shrink the baseline with (from web/):
 *   ESLINT_RATCHET_WRITE_BASELINE=1 node --test scripts/eslint-ratchet.test.mjs
 * That refuses to write while there is anything new, and creates the file when missing.
 *
 * Keys carry no line numbers: `file::max-lines`, or `file::rule::function name`.
 * The baseline must be sorted with no repeats, and never hold anything the baseline on
 * origin/main does not (a hand edit cannot grow it).
 */
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative } from 'node:path';
import { after, describe, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const configPath = join(root, 'eslint.ratchet.config.mjs');
const baselinePath = join(root, 'tools', 'eslint-ratchet', 'baseline.json');
const eslintBin = join(root, 'node_modules', 'eslint', 'bin', 'eslint.js');
const baselineRel = 'web/tools/eslint-ratchet/baseline.json';

/** Offender keys for `target` (a folder under `cwd`), sorted. */
function offenders(cwd, target) {
  const r = spawnSync(
    process.execPath,
    [eslintBin, '--no-config-lookup', '-c', configPath, '--format', 'json', target],
    { cwd, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 },
  );
  assert.ok(r.status === 0 || r.status === 1, `eslint failed (exit ${r.status}):\n${r.stderr}\n${r.stdout.slice(0, 2000)}`);
  const keys = new Set();
  for (const file of JSON.parse(r.stdout)) {
    const rel = relative(cwd, file.filePath).split('\\').join('/');
    for (const m of file.messages) {
      if (!m.ruleId && /noInlineConfig/.test(m.message)) continue; // the config ignores disable comments on purpose
      assert.ok(m.ruleId, `eslint reported a non-rule problem in ${rel}: ${m.message}`);
      if (m.ruleId === 'max-lines') keys.add(`${rel}::max-lines`);
      else keys.add(`${rel}::${m.ruleId}::${m.message.match(/'([^']+)'/)?.[1] ?? '<anonymous>'}`);
    }
  }
  return [...keys].sort();
}

function compare(current, baseline) {
  const base = new Set(baseline);
  const now = new Set(current);
  return { added: current.filter((k) => !base.has(k)), gone: baseline.filter((k) => !now.has(k)) };
}

const dirs = [];
function fixture(files) {
  const dir = mkdtempSync(join(tmpdir(), 'eslint-ratchet-'));
  dirs.push(dir);
  for (const [rel, body] of Object.entries(files)) {
    const p = join(dir, rel);
    mkdirSync(dirname(p), { recursive: true });
    writeFileSync(p, body);
  }
  return dir;
}
after(() => {
  for (const d of dirs) rmSync(d, { recursive: true, force: true });
});

const lines = (n, make) => Array.from({ length: n }, (_, i) => make(i)).join('\n');
const longFunction = (name, n) => `export function ${name}() {\n  let x = 0;\n${lines(n, (i) => `  x += ${i};`)}\n  return x;\n}\n`;
const branchy = (name, n) => `export function ${name}(x: number) {\n${lines(n, (i) => `  if (x === ${i}) return ${i};`)}\n  return -1;\n}\n`;

describe('eslint ratchet: the config on small fixtures', () => {
  test('a file over 500 code lines is reported; blanks and comments do not count', () => {
    const dir = fixture({
      'src/big.ts': lines(501, (i) => `export const a${i} = ${i};`) + '\n',
      'src/padded.ts': lines(500, (i) => `export const a${i} = ${i};`) + '\n' + lines(400, () => '// c') + lines(400, () => '') + '\n',
    });
    assert.deepEqual(offenders(dir, 'src'), ['src/big.ts::max-lines']);
  });

  test('a function over 200 code lines is reported; 200 passes', () => {
    const dir = fixture({
      'src/long.ts': longFunction('tooLong', 205),
      'src/fits.ts': longFunction('fits', 190),
    });
    assert.deepEqual(offenders(dir, 'src'), ['src/long.ts::max-lines-per-function::tooLong']);
  });

  test('complexity over 20 is reported; 20 passes', () => {
    const dir = fixture({
      'src/branchy.ts': branchy('branchy', 21), // 21 ifs -> complexity 22
      'src/ok.ts': branchy('fine', 19), // complexity 20
    });
    assert.deepEqual(offenders(dir, 'src'), ['src/branchy.ts::complexity::branchy']);
  });

  test('an inline disable comment does not hide an offender', () => {
    const dir = fixture({
      'src/hidden.ts': '/* eslint-' + 'disable complexity */\n' + branchy('hidden', 21),
    });
    assert.deepEqual(offenders(dir, 'src'), ['src/hidden.ts::complexity::hidden']);
  });

  test('clean control passes', () => {
    const dir = fixture({ 'src/ok.tsx': 'export default function Page() {\n  return <div />;\n}\n' });
    assert.deepEqual(offenders(dir, 'src'), []);
  });
});

describe('eslint ratchet: baseline comparison', () => {
  test('a new offender is added; a vanished one is gone', () => {
    assert.deepEqual(compare(['a', 'b'], ['b', 'c']), { added: ['a'], gone: ['c'] });
  });
  test('identical lists compare clean', () => {
    assert.deepEqual(compare(['a'], ['a']), { added: [], gone: [] });
  });
});

describe('eslint ratchet: this repository', () => {
  test('offenders match tools/eslint-ratchet/baseline.json exactly (shrink-only)', () => {
    assert.ok(existsSync(join(root, 'node_modules')), 'run `npm ci` in web/ first');
    const current = offenders(root, 'src');

    if (process.env.ESLINT_RATCHET_WRITE_BASELINE === '1') {
      const old = existsSync(baselinePath) ? JSON.parse(readFileSync(baselinePath, 'utf8')) : null;
      const { added } = compare(current, old ?? current);
      assert.deepEqual(added, [], 'refusing to write the baseline: there are new offenders. Fix them instead.');
      writeFileSync(baselinePath, `${JSON.stringify(current, null, 2)}\n`);
      return;
    }

    assert.ok(existsSync(baselinePath), 'tools/eslint-ratchet/baseline.json is missing');
    const baseline = JSON.parse(readFileSync(baselinePath, 'utf8'));
    assert.deepEqual(baseline, [...new Set(baseline)].sort(), 'baseline.json must be sorted with no repeated lines');
    const onMain = spawnSync('git', ['show', `origin/main:${baselineRel}`], { cwd: root, encoding: 'utf8' });
    if (onMain.status === 0) {
      const grown = compare(baseline, JSON.parse(onMain.stdout)).added;
      assert.deepEqual(grown, [], 'baseline.json grew against origin/main. It can only shrink:\n' + grown.join('\n'));
    }
    const { added, gone } = compare(current, baseline);
    assert.deepEqual(added, [], 'New offender. Split the file or function. (Never add to the baseline.)\n' + added.join('\n'));
    assert.deepEqual(
      gone,
      [],
      'These baseline entries no longer offend. Shrink the baseline: ESLINT_RATCHET_WRITE_BASELINE=1 node --test scripts/eslint-ratchet.test.mjs\n' +
        gone.join('\n'),
    );
  });
});
