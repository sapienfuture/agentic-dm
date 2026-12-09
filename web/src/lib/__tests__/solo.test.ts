import { afterEach, describe, expect, it, vi } from 'vitest'

import { soloAPI, writeSheet } from '@/lib/solo'

function fakeFetch(reply: unknown) {
  const calls: { url: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: init?.body ? JSON.parse(String(init.body)) : undefined })
    return new Response(JSON.stringify(reply), { status: 200 })
  }))
  return calls
}

afterEach(() => vi.unstubAllGlobals())

describe('solo api client', () => {
  it('a manual edit posts the fields beside why: "manual"', async () => {
    const calls = fakeFetch({})
    await writeSheet('camp', 'Tess', { hp: 9 })
    expect(calls[0].url).toMatch(/\/table\/character\/state$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', pc: 'Tess', hp: 9, why: 'manual' })
  })

  it('a tray roll sends only the expression: the server rolls', async () => {
    const calls = fakeFetch({ event: {} })
    await soloAPI.roll('camp', 's1', '2d6+3')
    expect(calls[0].url).toMatch(/\/solo\/roll$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', session: 's1', expression: '2d6+3' })
  })

  it('a turn sends the words as `message`', async () => {
    const calls = fakeFetch({ events: [] })
    await soloAPI.turn('camp', 's1', 'I open the door')
    expect(calls[0].url).toMatch(/\/solo\/turn$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', session: 's1', message: 'I open the door' })
  })

  it('opens or resumes through /solo/session', async () => {
    const calls = fakeFetch({ session: { id: 's1' }, events: [], battle: null, pending: [] })
    await soloAPI.start('camp', 'Tess')
    expect(calls[0].url).toMatch(/\/solo\/session$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', pc: 'Tess' })
  })

  it('undo names the change and returns the event', async () => {
    const calls = fakeFetch({ event: { id: 'e9' }, vitals: {} })
    const event = await soloAPI.undo('camp', 's1', 'c7')
    expect(event).toEqual({ id: 'e9' })
    expect(calls[0].url).toMatch(/\/solo\/undo$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', session: 's1', change: 'c7' })
  })
})

import { mergeEvents, type SoloEvent } from '@/lib/solo'

const change = (id: string, seq: number, status: 'proposed' | 'applied'): SoloEvent => ({
  kind: 'sheet_change', id, seq, at: '', status, change: null, pc: 'p', fields: {},
  reason: '', source: 'gm', by: 'gm', needs_ok: '', sheet_log: null,
})

describe('merging events', () => {
  it('an event seen again replaces its row and order follows seq', () => {
    const turn: SoloEvent = {
      kind: 'turn', id: 't', seq: 1, at: '', player: 'p', reply: null, checks: [], replied_at: null,
    }
    const merged = mergeEvents([change('c', 3, 'proposed'), turn], [change('c', 3, 'applied')])
    expect(merged.map((e) => e.seq)).toEqual([1, 3])
    expect(merged[1]).toMatchObject({ status: 'applied' })
  })
})
