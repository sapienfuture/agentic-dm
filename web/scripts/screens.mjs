/**
 * Screen harness: seed a throwaway table, start the backend and `next dev`, and
 * hand back a Playwright page. Used by dm-design-review (screenshots) and the solo
 * flow sweep (walks). No paid model: the backend runs with MODEL_AUTH=fake. No real
 * data: the database must be the test Neo4j on 7688 (`backendEnv` refuses others).
 *
 * As a library (run from web/; Playwright is preinstalled in cloud sessions):
 *
 *   import { openScreens } from './scripts/screens.mjs'
 *   const run = await openScreens({ slug: 'pytest-screens' })
 *   run.seeded            // { campaign, pc, session, path } from seed_screens.py
 *   run.url(path)         // absolute URL; `{slug}` in path becomes the campaign
 *   run.page              // a Playwright page at 1440 x 900
 *   await run.stopBackend(); await run.startBackend()   // or run.restartBackend()
 *   await run.close()     // browser, next dev and backend; the table is left seeded
 *
 * As a command, screenshots each path at 1440 and 390 wide into --out (keep it
 * outside the repo):
 *
 *   node scripts/screens.mjs --slug pytest-screens --out /tmp/screens --path '/c/{slug}/solo'
 *
 * Needs: the test Neo4j up (`docker compose up -d neo4j-test`), `uv sync`, `npm ci`.
 */
import { spawn, spawnSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { createRequire } from 'node:module'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const REPO = path.resolve(WEB, '..')
const TEST_PORT = '7688'

export const VIEWPORTS = [
  { name: 'desktop', width: 1440, height: 900 },
  { name: 'phone', width: 390, height: 844 },
]

/** The backend's environment: stand-in model, the test database, an open gate. */
export function backendEnv(base = process.env) {
  const uri = base.NEO4J_URI || `bolt://localhost:${TEST_PORT}`
  let port = ''
  try {
    port = new URL(uri.replace(/^[a-z+]+:/, 'http:')).port
  } catch {
    port = ''
  }
  if (port !== TEST_PORT) {
    throw new Error(`refusing ${uri}: screens run only against the test Neo4j on port ${TEST_PORT}`)
  }
  return { ...base, NEO4J_URI: uri, MODEL_AUTH: 'fake', ACCESS_TOKENS: '' }
}

export function parseArgs(argv) {
  const got = { slug: 'pytest-screens', out: '', paths: [] }
  for (let i = 0; i < argv.length; i += 2) {
    const [flag, value] = [argv[i], argv[i + 1]]
    if (flag === '--slug') got.slug = value
    else if (flag === '--out') got.out = value
    else if (flag === '--path') got.paths.push(value)
    else throw new Error(`unknown flag ${flag}; use --slug, --out, --path`)
  }
  if (!got.paths.length) got.paths.push('/c/{slug}/solo')
  return got
}

async function waitFor(url, what, ms = 120_000) {
  const until = Date.now() + ms
  while (Date.now() < until) {
    try {
      const res = await fetch(url)
      if (res.status < 500) return
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500))
  }
  throw new Error(`${what} did not answer at ${url} within ${ms / 1000}s`)
}

function stop(child) {
  if (!child || child.exitCode !== null) return Promise.resolve()
  return new Promise((resolve) => {
    child.once('exit', resolve)
    try {
      process.kill(-child.pid, 'SIGTERM') // the whole group: uv and next spawn children
    } catch {
      child.kill('SIGTERM')
    }
  })
}

function start(cmd, args, { cwd, env, log }) {
  const child = spawn(cmd, args, { cwd, env, detached: true, stdio: ['ignore', 'pipe', 'pipe'] })
  const lines = []
  const keep = (chunk) => {
    lines.push(...String(chunk).split('\n'))
    lines.splice(0, Math.max(0, lines.length - 200))
    if (log) process.stderr.write(chunk)
  }
  child.stdout.on('data', keep)
  child.stderr.on('data', keep)
  child.tail = () => lines.slice(-40).join('\n')
  return child
}

export async function openScreens({
  slug = 'pytest-screens', backendPort = 8000, webPort = 3000, log = false,
} = {}) {
  const env = backendEnv()
  const seeded = spawnSync('uv', ['run', 'python', '-m', 'backend.scripts.seed_screens', '--slug', slug],
    { cwd: REPO, env, encoding: 'utf8' })
  if (seeded.status !== 0) throw new Error(`seed_screens failed:\n${seeded.stderr || seeded.stdout}`)
  const table = JSON.parse(seeded.stdout.trim().split('\n').pop())

  const api = `http://127.0.0.1:${backendPort}`
  let backend = null
  const startBackend = async () => {
    backend = start('uv', ['run', 'uvicorn', 'backend.api.main:app', '--host', '127.0.0.1',
      '--port', String(backendPort)], { cwd: REPO, env, log })
    try {
      await waitFor(`${api}/health`, 'the backend')
    } catch (e) {
      throw new Error(`${e.message}\n${backend.tail()}`)
    }
  }
  const stopBackend = async () => { await stop(backend); backend = null }
  await startBackend()

  const web = start('npx', ['next', 'dev', '--port', String(webPort), '--hostname', '127.0.0.1'], {
    cwd: WEB, log,
    env: { ...process.env, NEXT_PUBLIC_API_BASE: `${api}/api`, NEXT_TELEMETRY_DISABLED: '1' },
  })
  const base = `http://127.0.0.1:${webPort}`
  try {
    await waitFor(base, 'next dev', 180_000)
  } catch (e) {
    await stopBackend(); await stop(web)
    throw new Error(`${e.message}\n${web.tail()}`)
  }

  const { chromium } = createRequire(import.meta.url)('playwright')
  const browser = await chromium.launch()
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()

  return {
    seeded: table,
    page,
    browser,
    url: (p) => base + p.replaceAll('{slug}', table.campaign),
    startBackend,
    stopBackend,
    restartBackend: async () => { await stopBackend(); await startBackend() },
    close: async () => { await browser.close(); await stop(web); await stopBackend() },
  }
}

/** Screenshot each path at each width; returns the files written. */
export async function shoot(run, paths, out) {
  mkdirSync(out, { recursive: true })
  const files = []
  for (const p of paths) {
    for (const v of VIEWPORTS) {
      await run.page.setViewportSize({ width: v.width, height: v.height })
      await run.page.goto(run.url(p), { waitUntil: 'networkidle' })
      // The dev-only Next badge sits over the dice tray; it is not part of the screen.
      await run.page.addStyleTag({ content: 'nextjs-portal { display: none !important; }' })
      await run.page.waitForTimeout(500)
      const name = `${p.replace('{slug}', 'slug').replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '') || 'home'}-${v.width}.png`
      const file = path.join(out, name)
      await run.page.screenshot({ path: file, fullPage: true })
      files.push(file)
    }
  }
  return files
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = parseArgs(process.argv.slice(2))
  if (!args.out) throw new Error('--out is required: a folder outside the repo for the screenshots')
  if (path.resolve(args.out).startsWith(REPO + path.sep)) {
    throw new Error(`refusing --out ${args.out}: screenshots stay outside the repo`)
  }
  const run = await openScreens({ slug: args.slug })
  try {
    for (const file of await shoot(run, args.paths, args.out)) console.log(file)
  } finally {
    await run.close()
  }
}
