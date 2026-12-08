/**
 * Design map for web/ (docs/design-map.md owns the rule):
 *   - screens (src/app) import components and lib;
 *   - components import lib, never screens;
 *   - lib imports neither;
 *   - no import loops.
 * Test files are left out of the layer rule, the way the backend leaves out
 * its composition roots (a lib test may render a component), but not out of
 * the loop check. Imports are read from the
 * source text (static, dynamic and re-exports), so nothing is built or run.
 * Each rule is shown failing on a planted fixture and passing a clean control.
 */
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, relative, resolve } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const webRoot = join(dirname(fileURLToPath(import.meta.url)), '..');
const LAYERS = ['app', 'components', 'lib'];
// What each layer may import, besides itself.
const ALLOWED = { app: ['components', 'lib'], components: ['lib'], lib: [] };
const SPEC = /(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)['"]([^'"]+)['"]/g;

function sourceFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = join(dir, e.name);
    if (e.isDirectory()) return sourceFiles(p);
    return /\.(ts|tsx|mts|js|jsx|mjs)$/.test(e.name) ? [p] : [];
  });
}

/** The file an import names; null for a package; undefined if a local path resolves to nothing. */
function resolveSpec(src, from, spec) {
  let base;
  if (spec.startsWith('@/')) base = join(src, spec.slice(2));
  else if (spec.startsWith('.')) base = resolve(dirname(from), spec);
  else return null;
  const exts = ['.ts', '.tsx', '.mts', '.js', '.jsx', '.mjs'];
  const tries = ['', ...exts, ...exts.map((e) => `/index${e}`)];
  for (const t of tries) {
    const p = base + t;
    if (existsSync(p) && statSync(p).isFile()) return p;
  }
  return undefined;
}

const layerOf = (src, file) => relative(src, file).split('/')[0];
const isTest = (src, file) => /(^|\/)__tests__\/|\.test\.[^/]+$/.test(relative(src, file));

/** Every rule break and loop under one src/ folder, as readable strings. */
function designProblems(src) {
  const files = sourceFiles(src);
  const edges = new Map(files.map((f) => [f, new Set()]));
  const problems = [];
  for (const f of files) {
    for (const [, spec] of readFileSync(f, 'utf8').matchAll(SPEC)) {
      const target = resolveSpec(src, f, spec);
      if (target === undefined) {
        problems.push(`unresolved import ${spec} in ${relative(src, f)}: teach resolveSpec its form`);
        continue;
      }
      if (!target || target === f) continue;
      edges.get(f)?.add(target);
      const [a, b] = [layerOf(src, f), layerOf(src, target)];
      if (LAYERS.includes(a) && !isTest(src, f) && a !== b && !ALLOWED[a].includes(b)) {
        problems.push(`${a} may not import ${b}: ${relative(src, f)} imports ${relative(src, target)}`);
      }
    }
  }
  return [...problems, ...findLoops(edges, src)];
}

function findLoops(edges, src) {
  const state = new Map();
  const stack = [];
  const loops = [];
  const visit = (v) => {
    state.set(v, 'open');
    stack.push(v);
    for (const w of edges.get(v) ?? []) {
      if (state.get(w) === 'open') {
        const cycle = stack.slice(stack.indexOf(w)).map((p) => relative(src, p));
        loops.push(`import loop: ${cycle.join(' -> ')} -> ${relative(src, w)}`);
      } else if (!state.has(w)) visit(w);
    }
    stack.pop();
    state.set(v, 'done');
  };
  for (const v of [...edges.keys()].sort()) if (!state.has(v)) visit(v);
  return loops;
}

function fixture(files) {
  const dir = mkdtempSync(join(tmpdir(), 'design-map-'));
  for (const [rel, body] of Object.entries(files)) {
    mkdirSync(dirname(join(dir, rel)), { recursive: true });
    writeFileSync(join(dir, rel), body);
  }
  return dir;
}

const CLEAN = {
  'app/page.tsx': "import { Card } from '@/components/Card';\nimport { get } from '@/lib/api';\n",
  'components/Card.tsx': "import { get } from '../lib/api';\nexport const Card = () => get;\n",
  'lib/api.ts': "export const get = () => import('./when');\n",
  'lib/when.ts': 'export const now = 1;\n',
};

function check(files) {
  const dir = fixture(files);
  try {
    return designProblems(dir);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('web/src follows the design map today', () => {
  assert.deepEqual(designProblems(join(webRoot, 'src')), []);
});

test('a clean control passes', () => {
  assert.deepEqual(check(CLEAN), []);
});

test('lib importing a component fails, naming both files', () => {
  const problems = check({ ...CLEAN, 'lib/when.ts': "export { Card } from '@/components/Card';\n" });
  assert.ok(problems.includes('lib may not import components: lib/when.ts imports components/Card.tsx'), problems);
});

test('lib importing a screen fails', () => {
  const problems = check({ ...CLEAN, 'lib/when.ts': "const p = () => import('@/app/page');\n" });
  assert.ok(problems.includes('lib may not import app: lib/when.ts imports app/page.tsx'), problems);
});

test('a component importing a screen fails', () => {
  const problems = check({ ...CLEAN, 'components/Card.tsx': "import Page from '../app/page';\nexport const Card = Page;\n" });
  assert.deepEqual(problems, [
    'components may not import app: components/Card.tsx imports app/page.tsx',
    'import loop: app/page.tsx -> components/Card.tsx -> app/page.tsx',
  ]);
});

test('a test file may reach across layers', () => {
  assert.deepEqual(check({ ...CLEAN, 'lib/__tests__/api.test.ts': "import { Card } from '@/components/Card';\n" }), []);
});

test('a local import that resolves to nothing fails instead of being skipped', () => {
  const problems = check({ ...CLEAN, 'lib/when.ts': "import { x } from '@/components/Gone';\n" });
  assert.deepEqual(problems, ['unresolved import @/components/Gone in lib/when.ts: teach resolveSpec its form']);
});

test('an import loop fails', () => {
  const problems = check({ ...CLEAN, 'lib/when.ts': "import { get } from './api';\nexport const now = get;\n" });
  assert.deepEqual(problems, ['import loop: lib/api.ts -> lib/when.ts -> lib/api.ts']);
});
