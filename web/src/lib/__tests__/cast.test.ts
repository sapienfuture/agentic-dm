/** The cast call: its shape, `plane` included, is the rooms' contract. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

function withStorage() {
  const store = new Map<string, string>()
  vi.stubGlobal('window', {
    location: { protocol: 'http:', hostname: 'localhost' },
    localStorage: {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    },
  })
}

describe('the cast call', () => {
  beforeEach(() => {
    vi.resetModules()
    vi.unstubAllGlobals()
    withStorage()
  })
  afterEach(() => vi.unstubAllGlobals())

  it('asks for one campaign and returns its rows', async () => {
    const seen: string[] = []
    vi.stubGlobal('fetch', async (url: string) => {
      seen.push(url)
      return new Response(
        JSON.stringify({
          cast: [{
            id: 'e-1', name: 'the coachman', kind: 'npc',
            as_name: 'the coachman', at_session: 's1', blurb: '', portrait: '',
            // Where the figure came from (not `as_name`): the room's provenance mark.
            plane: 'canon',
          }],
        }),
        { status: 200 },
      )
    })
    const { tableAPI } = await import('@/lib/api')
    const got = await tableAPI.cast('p13-home')
    expect(seen[0]).toContain('/table/cast?campaign=p13-home')
    expect(got.cast[0].name).toBe('the coachman')
  })

  it('returns the plane the room marks provenance from', async () => {
    // The Cast room reads `plane` for yours, book, or (empty) no mark.
    vi.stubGlobal('fetch', async () =>
      new Response(
        JSON.stringify({
          cast: [{
            id: 'e-1', name: 'Ireena', kind: 'npc', as_name: '',
            at_session: 's1', blurb: '', portrait: '', plane: 'campaign',
          }],
        }),
        { status: 200 },
      ))
    const { tableAPI } = await import('@/lib/api')
    const got = await tableAPI.cast('p13-home')
    expect(got.cast[0].plane).toBe('campaign')
  })
})
