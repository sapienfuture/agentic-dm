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

  it('undo names the change', async () => {
    const calls = fakeFetch({ events: [] })
    await soloAPI.undo('camp', 's1', 'c7')
    expect(calls[0].url).toMatch(/\/solo\/undo$/)
    expect(calls[0].body).toEqual({ campaign: 'camp', session: 's1', change: 'c7' })
  })
})

import { escalationNow, mergeEvents, type SoloEvent } from '@/lib/solo'

const change = (seq: number, status: 'proposed' | 'applied'): SoloEvent => ({
  kind: 'sheet_change', seq, at: '', id: 'c1', status, field: 'f', label: 'F', from: 1, to: 0, reason: '',
})

describe('merging events', () => {
  it('a change seen again replaces its old row and order follows seq', () => {
    const turn: SoloEvent = { kind: 'turn', seq: 1, at: '', player: 'p', gm: 'g', flags: [] }
    const merged = mergeEvents([turn, change(2, 'proposed')], [change(2, 'applied')])
    expect(merged).toHaveLength(2)
    expect(merged[1]).toMatchObject({ status: 'applied' })
  })

  it('the escalation die is the last battle event, and none after the battle ends', () => {
    const start: SoloEvent = { kind: 'battle_start', seq: 1, at: '', escalation: 0 }
    const round: SoloEvent = { kind: 'round', seq: 2, at: '', escalation: 2 }
    const end: SoloEvent = { kind: 'battle_end', seq: 3, at: '' }
    expect(escalationNow([start, round])).toBe(2)
    expect(escalationNow([start, round, end])).toBeNull()
    expect(escalationNow([])).toBeNull()
  })
})
