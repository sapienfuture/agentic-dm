// @vitest-environment jsdom
/**
 * The one page two people open and see two products: "What's next" or
 * `Tonight`. A player keeps the RSVP buttons and the ask box, and is never
 * sent the running order or the DM's cast (each a 403).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Whoami } from '@/lib/api'

let seat: Whoami = { identified: true, role: 'player', reader: 'kira' }
let labCalls = 0

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p13-home' }),
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      whoami: async () => seat,
      sittings: async () => ({
        sittings: [{
          id: 's1', on: 'Thursday Sep 11, 7pm', note: '',
          yes: 0, no: 0, maybe: 0, mine: '', seated: 5, unanswered: 5,
        }],
      }),
      sessions: async () => ({ sessions: [] }),
      log: async () => ({ log: [] }),
      inventory: async () => ({ held: [] }),
      maps: async () => ({ maps: [] }),
      // `Tonight` calls `characters` too; unmocked, the real function hits the network.
      characters: async () => ({ characters: [] }),
    },
    labAPI: {
      ...real.labAPI,
      runningOrder: async () => {
        labCalls += 1
        return { sections: [{
          section_id: 'sec-1', heading: 'The Old Bonegrinder', chapter: 'Ch 6',
          origin: 'canon', skipped: false,
        }] }
      },
      elements: async () => {
        labCalls += 1
        return { elements: [{ entity_id: 'e-1', name: 'Ireena', role: 'burgomaster' }] }
      },
    },
  }
})

import CampaignHome from '@/app/c/[campaign]/page'

describe('a player at the table', () => {
  beforeEach(() => {
    labCalls = 0
    seat = { identified: true, role: 'player', reader: 'kira' }
  })

  it('opens on Tonight, not on the DM prep column', async () => {
    render(<CampaignHome />)
    // By role: 'Tonight' is also the nav tab.
    expect(await screen.findByRole('heading', { name: 'Tonight' })).toBeTruthy()
    expect(screen.queryByText(/What.s next/)).toBeNull()
    expect(screen.queryByText(/your cast/)).toBeNull()
  })

  it('keeps the RSVP buttons -- the only way to answer a proposed evening', async () => {
    render(<CampaignHome />)
    await screen.findByText(/Thursday Sep 11/)
    for (const answer of ['yes', 'maybe', 'no']) {
      expect(screen.getByRole('button', { name: answer })).toBeTruthy()
    }
    // One list, not two.
    expect(screen.getAllByText(/Thursday Sep 11/).length).toBe(1)
  })

  it('keeps the ask box -- as a gesture now, not a panel on this page', async () => {
    // The ask box lives in `Shell` only; no second inline copy.
    render(<CampaignHome />)
    await screen.findByRole('heading', { name: 'Tonight' })
    expect(screen.queryByPlaceholderText(/burgomaster/)).toBeNull()
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(screen.getByPlaceholderText(/burgomaster/)).toBeTruthy()
    // Retrieval only, and no way to propose an evening: that is the DM's.
    expect(screen.queryByPlaceholderText('another evening')).toBeNull()
  })

  it('asks for none of the DM-only reads', async () => {
    render(<CampaignHome />)
    await screen.findByRole('heading', { name: 'Tonight' })
    await waitFor(() => expect(screen.getByText(/Thursday Sep 11/)).toBeTruthy())
    expect(labCalls).toBe(0)
  })
})

describe('the DM at the same address', () => {
  beforeEach(() => {
    labCalls = 0
    seat = { identified: true, role: 'dm', reader: 'chris' }
  })

  it('opens on the running order and their own cast', async () => {
    render(<CampaignHome />)
    expect(await screen.findByText(/What.s next/)).toBeTruthy()
    expect(await screen.findByText('The Old Bonegrinder')).toBeTruthy()
    expect(screen.getByText('Ireena')).toBeTruthy()
  })

  it('gets no Tonight room, and can propose an evening', async () => {
    render(<CampaignHome />)
    await screen.findByText(/What.s next/)
    expect(screen.queryByRole('heading', { name: 'Tonight' })).toBeNull()
    await waitFor(() =>
      expect(screen.getByPlaceholderText('another evening')).toBeTruthy())
  })
})
