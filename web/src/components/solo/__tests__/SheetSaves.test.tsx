// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SystemDeclaration } from '@/lib/solo'

const base = {
  default: null, min: null, max: null, max_len: null, in_play: true,
  choices: [], subfields: [], group: 'Core', vocabulary: '',
}
const SYSTEM: SystemDeclaration = {
  key: 'saves-test', name: 'Saves Test', conditions: [],
  fields: [{
    ...base, name: 'powers', label: 'Powers', kind: 'records', default: [], max_len: 10,
    subfields: [
      { ...base, name: 'name', label: 'Name', kind: 'text', default: '' },
      { ...base, name: 'usage', label: 'Usage', kind: 'choice', choices: ['at will', 'per battle'], default: 'at will' },
    ],
  }],
}
const START = { powers: [{ name: 'Flame', usage: 'at will' }, { name: 'Frost', usage: 'at will' }] }

type Row = { name: string; usage: string }

const h = vi.hoisted(() => ({
  server: {} as Record<string, unknown>,
  writes: [] as Array<{ fields: Record<string, unknown>; done: () => void; fail: (e: Error) => void }>,
  loadGate: null as null | Promise<void>,
}))

vi.mock('next/navigation', () => ({ useParams: () => ({ campaign: 'camp' }) }))
vi.mock('@/components/product/Shell', () => ({ Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }))
vi.mock('@/lib/api', () => ({
  describeFailure: (e: unknown) => (e instanceof Error ? e.message : String(e)),
  tableAPI: {
    characters: async () => ({ characters: [{ id: 'pc1', active: true }] }),
    character: async () => {
      const snapshot = JSON.parse(JSON.stringify(h.server))
      if (h.loadGate) await h.loadGate
      return { vitals: snapshot, labels: [] }
    },
  },
}))
// The sheet is under test, not the mic: the server says it runs no speech engine.
vi.mock('@/lib/speech', async (orig) => ({
  ...(await orig<typeof import('@/lib/speech')>()),
  speechEngine: async () => 'none',
}))
vi.mock('@/lib/solo', async (orig) => ({
  ...(await orig<typeof import('@/lib/solo')>()),
  systemOf: async () => SYSTEM,
  soloAPI: {
    turn: async () => { throw new Error('Turn failed') },
    log: async () => ({ events: [], battle: { round: 3, escalation: 2 } }),
    start: async () => ({ session: { id: 's1' }, events: [], battle: null }) },
  writeSheet: (_c: string, _p: string, fields: Record<string, unknown>) =>
    new Promise<void>((resolve, reject) => {
      h.writes.push({
        fields,
        done: () => { Object.assign(h.server, fields); resolve() },
        fail: (e) => reject(e),
      })
    }),
}))

import SoloPage from '../../../app/c/[campaign]/solo/page'

const rowsOf = (fields: Record<string, unknown>) => fields.powers as Row[]
const usage = (n: number) => screen.getByLabelText(`Usage ${n}`) as HTMLSelectElement
const nameBox = (n: number) => screen.getByLabelText(`Name ${n}`) as HTMLInputElement
const setUsage = (n: number, v: string) => fireEvent.change(usage(n), { target: { value: v } })
const rename = (n: number, v: string) => {
  fireEvent.change(nameBox(n), { target: { value: v } })
  fireEvent.blur(nameBox(n))
}
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })

beforeEach(async () => {
  h.server = JSON.parse(JSON.stringify(START))
  h.writes = []
  h.loadGate = null
  render(<SoloPage />)
  await screen.findByLabelText('Usage 1')
})
afterEach(cleanup)

describe('quick sheet edits', () => {
  it('a second quick edit to the same row keeps the first', async () => {
    setUsage(1, 'per battle')
    rename(1, 'Fire lash')
    await flush()
    expect(h.writes).toHaveLength(1)
    await act(async () => h.writes[0].done())
    await waitFor(() => expect(h.writes).toHaveLength(2))
    expect(rowsOf(h.writes[1].fields)[0]).toEqual({ name: 'Fire lash', usage: 'per battle' })
    expect(rowsOf(h.writes[1].fields)[1]).toEqual({ name: 'Frost', usage: 'at will' })
  })

  it('the second edit builds on the first even while the sheet is still re-reading', async () => {
    // The sweep's case: the save lands fast, the re-read is slow, the second edit comes in between.
    let release = () => {}
    h.loadGate = new Promise<void>((r) => { release = r })
    setUsage(1, 'per battle')
    await flush()
    await act(async () => h.writes[0].done())
    rename(1, 'Fire lash')
    await flush()
    expect(rowsOf(h.writes[1].fields)[0]).toEqual({ name: 'Fire lash', usage: 'per battle' })
    await act(async () => { release() })
  })

  it('sends writes one at a time, in the order made', async () => {
    setUsage(1, 'per battle')
    rename(2, 'Ice')
    setUsage(2, 'per battle')
    await flush()
    expect(h.writes).toHaveLength(1)
    await act(async () => h.writes[0].done())
    await waitFor(() => expect(h.writes).toHaveLength(2))
    expect(rowsOf(h.writes[1].fields)[1].name).toBe('Ice')
    await flush()
    expect(h.writes).toHaveLength(2)
    await act(async () => h.writes[1].done())
    await waitFor(() => expect(h.writes).toHaveLength(3))
    expect(rowsOf(h.writes[2].fields).map((r) => r.usage)).toEqual(['per battle', 'per battle'])
  })

  it('a reload finishing during a later edit does not revert the screen', async () => {
    let release = () => {}
    setUsage(1, 'per battle')
    await flush()
    h.loadGate = new Promise<void>((r) => { release = r })
    // The first write lands; the reload it starts reads the server and is held.
    await act(async () => h.writes[0].done())
    // A later edit is made while that older read is still on its way.
    rename(2, 'Ice')
    expect(nameBox(2).value).toBe('Ice')
    await act(async () => { release() })
    await flush()
    expect(nameBox(2).value).toBe('Ice')
    expect(usage(1).value).toBe('per battle')
    h.loadGate = null
    await waitFor(() => expect(h.writes).toHaveLength(2))
    await act(async () => h.writes[1].done())
    await flush()
    expect(nameBox(2).value).toBe('Ice')
  })

  it('a failed write shows the error and ends on the server values', async () => {
    setUsage(1, 'per battle')
    await flush()
    await act(async () => h.writes[0].fail(new Error('Sheet refused')))
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Sheet refused')
    await waitFor(() => expect(usage(1).value).toBe('at will'))
    expect(nameBox(1).value).toBe('Flame')
  })
})

it('refreshes the battle and sheet after a failed turn and keeps the error visible', async () => {
  h.server = { powers: [{ name: 'Updated', usage: 'at will' }] }
  fireEvent.change(screen.getByLabelText('Your move'), { target: { value: 'Advance' } })
  fireEvent.click(screen.getByText('Send'))
  await screen.findByText('Turn failed')
  await screen.findByText(/Round 3 · Escalation die: 2/)
  await waitFor(() => expect(nameBox(1).value).toBe('Updated'))
  expect(screen.getByRole('alert').textContent).toContain('Turn failed')
})
