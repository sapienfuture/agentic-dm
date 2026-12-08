// @vitest-environment jsdom
/**
 * The Journal as a scrapbook: the latest night expanded, earlier nights as
 * compact cards, at zero, one and several nights, with `<SourceMark>` on `plane`.
 */
import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { LogNight } from '@/lib/api'

let nights: LogNight[] = []
let failing = false

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p13-home' }),
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      log: async () => {
        if (failing) throw new TypeError('Failed to fetch')
        return { log: nights }
      },
      // Mocked so the real `Shell` makes no live fetch, which would reject after
      // teardown and fail vitest intermittently.
      whoami: async () => ({ identified: true, role: 'player', reader: 'kira' }),
    },
  }
})

import LogPage from '@/app/c/[campaign]/log/page'

function night(over: Partial<LogNight>): LogNight {
  return {
    number: 1,
    title: '',
    held_on: '',
    learned: [],
    ...over,
  }
}

function learned(over: Partial<LogNight['learned'][number]>) {
  return { id: 'e-1', name: 'Ismark', kind: 'who' as const, plane: '', ...over }
}

// Earlier nights are the `.rounded-md.border.border-line.p-3` cards; the
// expanded night is the `.border-l` list.
const compactCards = (container: HTMLElement) =>
  container.querySelectorAll('.rounded-md.border.border-line.p-3')
const expandedList = (container: HTMLElement) => container.querySelectorAll('.border-l')

describe('the Journal', () => {
  afterEach(() => {
    failing = false
  })

  it('says nothing has happened yet, for a table with no nights', async () => {
    nights = []
    const { container } = render(<LogPage />)
    expect(await screen.findByText(/nothing yet/i)).toBeTruthy()
    expect(expandedList(container).length).toBe(0)
    expect(compactCards(container).length).toBe(0)
  })

  it('expands the only night, and shows no earlier-nights cards for it', async () => {
    nights = [
      night({ number: 1, title: 'The Road In', learned: [learned({ name: 'Ismark' })] }),
    ]
    const { container } = render(<LogPage />)
    expect(await screen.findByText('Ismark')).toBeTruthy()
    expect(expandedList(container).length).toBe(1)
    expect(compactCards(container).length).toBe(0)
  })

  it('expands only the latest of several nights; the rest are compact cards', async () => {
    nights = [
      night({ number: 3, title: 'The Castle', learned: [learned({ id: 'e-3', name: 'Strahd' })] }),
      night({ number: 2, title: 'The Village', learned: [learned({ id: 'e-2', name: 'Ismark' })] }),
      night({ number: 1, title: 'The Road In', learned: [learned({ id: 'e-1', name: 'Rictavio' })] }),
    ]
    const { container } = render(<LogPage />)
    expect(await screen.findByText('Strahd')).toBeTruthy()
    expect(screen.getByText('Ismark')).toBeTruthy()
    expect(screen.getByText('Rictavio')).toBeTruthy()
    // One expanded night, two compact cards.
    expect(expandedList(container).length).toBe(1)
    expect(compactCards(container).length).toBe(2)
    // Each keeps its own anchor, so `Tonight`'s trail still lands.
    expect(container.querySelector('#session-3')).toBeTruthy()
    expect(container.querySelector('#session-2')).toBeTruthy()
    expect(container.querySelector('#session-1')).toBeTruthy()
  })

  it("marks a campaign-plane learned row YOURS and a canon one BOOK, from plane", async () => {
    nights = [
      night({
        number: 1,
        learned: [
          learned({ id: 'e-yours', name: 'the coachman', plane: 'campaign' }),
          learned({ id: 'e-book', name: 'Ismark', plane: 'canon' }),
        ],
      }),
    ]
    render(<LogPage />)
    await screen.findByText('the coachman')
    expect(screen.getByText(/YOURS/)).toBeTruthy()
    expect(screen.getByText(/BOOK/)).toBeTruthy()
  })

  it('renders no mark for a learned row with no recorded plane', async () => {
    // `LOG` coalesces plane to '', an expected row; it must not read as BOOK.
    nights = [
      night({ number: 1, learned: [learned({ id: 'e-unknown', name: 'A stranger', plane: '' })] }),
    ]
    render(<LogPage />)
    await screen.findByText('A stranger')
    expect(screen.queryByText(/BOOK/)).toBeNull()
    expect(screen.queryByText(/YOURS/)).toBeNull()
  })

  it('marks a compact card row too, not only the expanded night', async () => {
    nights = [
      night({ number: 2, title: 'Latest', learned: [learned({ id: 'e-latest', name: 'Latest thing' })] }),
      night({
        number: 1,
        title: 'Earlier',
        learned: [learned({ id: 'e-earlier', name: 'the coachman', plane: 'campaign' })],
      }),
    ]
    render(<LogPage />)
    await screen.findByText('the coachman')
    expect(screen.getByText(/YOURS/)).toBeTruthy()
  })

  // A dropped request must not render "Your DM has not shown the table anything" as fact.
  it('does not say nothing has been shown when the load failed -- it says the request failed', async () => {
    nights = []
    failing = true
    render(<LogPage />)
    await screen.findByText(/couldn.t reach the table/i)
    expect(screen.queryByText(/nothing yet/i)).toBeNull()
    expect(screen.queryByText(/TypeError/)).toBeNull()
  })
})
