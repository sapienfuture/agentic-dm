// @vitest-environment jsdom
/**
 * Everyone the table has met. Pins that only the alias appears, that the
 * provenance mark reads `plane`, never `as_name`, and the grid at one and nine.
 */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { CastMember } from '@/lib/api'

let castRows: CastMember[] = []

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p13-home' }),
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      cast: async () => ({ cast: castRows }),
      // Mocked so the real `Shell`'s `whoami` doesn't fetch after jsdom teardown
      // (an intermittent unhandled rejection).
      whoami: async () => ({ identified: true, role: 'player', reader: 'kira' }),
      assetURL: (id: string) => `https://assets.test/${id}`,
    },
  }
})

import CastPage from '@/app/c/[campaign]/cast/page'

function member(over: Partial<CastMember>): CastMember {
  return {
    id: 'e-1',
    name: 'Enna',
    kind: 'npc',
    as_name: '',
    at_session: '',
    blurb: '',
    portrait: '',
    plane: 'canon',
    ...over,
  }
}

describe('Cast', () => {
  it('shows only the alias a member was met under, never the true name', async () => {
    // The server never sends the true name; render `name` as given, never
    // rebuilt from `as_name`.
    castRows = [
      member({ id: 'e-coachman', name: 'the coachman', as_name: 'the coachman' }),
    ]
    render(<CastPage />)
    expect(await screen.findByText('the coachman')).toBeTruthy()
    expect(screen.queryByText(/rictavio/i)).toBeNull()
  })

  it('marks a campaign-plane member YOURS and a canon one BOOK, from plane, not as_name', async () => {
    // Same `as_name` on both, so reading it for provenance would show one mark
    // twice.
    castRows = [
      member({ id: 'e-yours', name: 'Ireena', plane: 'campaign', as_name: 'the wanderer' }),
      member({ id: 'e-book', name: 'Ismark', plane: 'canon', as_name: 'the wanderer' }),
    ]
    render(<CastPage />)
    await screen.findByText('Ireena')
    expect(screen.getByText(/YOURS/)).toBeTruthy()
    expect(screen.getByText(/BOOK/)).toBeTruthy()
  })

  it('asserts nothing when the graph never recorded a plane', async () => {
    // An empty plane is a real row: it gets no mark, as in `Tonight`, never
    // the book's.
    castRows = [member({ id: 'e-unknown', name: 'Nobody knows', plane: '' })]
    render(<CastPage />)
    await screen.findByText('Nobody knows')
    expect(screen.queryByText(/BOOK/)).toBeNull()
    expect(screen.queryByText(/YOURS/)).toBeNull()
  })

  it('renders a cast of one', async () => {
    castRows = [member({ id: 'e-solo', name: 'Solo' })]
    render(<CastPage />)
    expect(await screen.findByText('Solo')).toBeTruthy()
  })

  it('renders a cast of nine, wrapping rather than truncating', async () => {
    castRows = Array.from({ length: 9 }, (_, i) =>
      member({ id: `e-${i}`, name: `Member ${i}` }),
    )
    render(<CastPage />)
    for (const row of castRows) {
      expect(await screen.findByText(row.name)).toBeTruthy()
    }
  })
})
