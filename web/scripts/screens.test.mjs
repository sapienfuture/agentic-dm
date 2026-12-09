/**
 * The screen harness's promises that need no running app: the backend it starts
 * talks only to the stand-in model and the test Neo4j, open to the browser, and
 * the review's two widths are the ones the plan names. Starting the servers is
 * proved by a real review run in a cloud session, not here (CI's web job has no
 * Neo4j).
 */
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { backendEnv, parseArgs, VIEWPORTS } from './screens.mjs'

test('the backend gets the stand-in model, the test database and no gate', () => {
  const env = backendEnv({ NEO4J_URI: 'bolt://localhost:7688', MODEL_AUTH: 'api_key', ACCESS_TOKENS: 'x' })
  assert.equal(env.MODEL_AUTH, 'fake')
  assert.equal(env.NEO4J_URI, 'bolt://localhost:7688')
  assert.equal(env.ACCESS_TOKENS, '')
})

test('an unset database means the test one, never the default 7687', () => {
  assert.equal(backendEnv({}).NEO4J_URI, 'bolt://localhost:7688')
})

test('any database but port 7688 is refused', () => {
  for (const uri of ['bolt://localhost:7687', 'bolt://localhost', 'neo4j://db:17688']) {
    assert.throws(() => backendEnv({ NEO4J_URI: uri }), /7688/)
  }
})

test('the review shoots desktop at 1440 and phone at 390', () => {
  assert.deepEqual(VIEWPORTS.map((v) => v.width), [1440, 390])
})

test('the command line names a slug, an out folder and paths', () => {
  const got = parseArgs(['--slug', 'pytest-x', '--out', '/tmp/s', '--path', '/c/{slug}/solo', '--path', '/'])
  assert.equal(got.slug, 'pytest-x')
  assert.equal(got.out, '/tmp/s')
  assert.deepEqual(got.paths, ['/c/{slug}/solo', '/'])
  assert.deepEqual(parseArgs([]).paths, ['/c/{slug}/solo'])
})
