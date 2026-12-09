import { readdirSync, readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'

import { AGE, FIVE } from './fixtures'

const SRC = path.resolve(__dirname, '../../..')

function soloSources(): { file: string; text: string }[] {
  const walk = (dir: string): string[] =>
    readdirSync(dir).flatMap((n) => {
      const p = path.join(dir, n)
      if (n === '__tests__') return []
      return statSync(p).isDirectory() ? walk(p) : /\.tsx?$/.test(n) ? [p] : []
    })
  const files = [
    ...walk(path.join(SRC, 'components/solo')),
    ...walk(path.join(SRC, 'app/c/[campaign]/solo')),
    path.join(SRC, 'lib/solo.ts'),
  ]
  return files.map((file) => ({ file, text: readFileSync(file, 'utf8') }))
}

describe('the solo screen stays system-neutral and server-rolled', () => {
  it('has source files to check', () => {
    expect(soloSources().length).toBeGreaterThan(3)
  })

  it('makes no random number in the browser', () => {
    for (const { file, text } of soloSources()) {
      expect(text, file).not.toMatch(/Math\.random|getRandomValues|randomUUID/)
    }
  })

  it('hard-codes no field name from either declaration', () => {
    const names = new Set<string>()
    for (const decl of [AGE, FIVE]) {
      for (const f of decl.fields) {
        names.add(f.name)
        f.subfields.forEach((s) => names.add(s.name))
      }
    }
    for (const { file, text } of soloSources()) {
      for (const name of names) {
        expect(text, `${file} names "${name}"`).not.toMatch(new RegExp(`['"\`]${name}['"\`]`))
      }
    }
  })
})
