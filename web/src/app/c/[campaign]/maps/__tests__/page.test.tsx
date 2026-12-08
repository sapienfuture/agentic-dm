// @vitest-environment jsdom
/**
 * The room that had no door.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('next/navigation', () => ({ useParams: () => ({ campaign: 'p13-home' }) }))
vi.mock('@/components/product/Shell', () => ({
  Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock('@/lib/api', () => ({
  tableAPI: {
    maps: async () => ({ maps: [
      { id: 'm1', name: 'The Jolly Pelican — lower deck', place: 'the-pelican' },
      { id: 'm2', name: 'Revel’s End — tier 3', place: 'revels-end' },
    ] }),
  },
}))

import MapsPage from '@/app/c/[campaign]/maps/page'

describe('the Maps room', () => {
  it('lists the maps this table has been shown', async () => {
    render(<MapsPage />)
    await waitFor(() => expect(screen.getByText(/Jolly Pelican/)).toBeTruthy())
    expect(screen.getByText(/Revel’s End/)).toBeTruthy()
  })

  it('links each one to the map itself', async () => {
    render(<MapsPage />)
    const link = await screen.findByRole('link', { name: /Jolly Pelican/ })
    expect(link.getAttribute('href')).toBe('/c/p13-home/m/m1')
  })

  it('does not say the room is empty before the fetch has answered', async () => {
    // No empty sentence before the load answers.
    render(<MapsPage />)
    expect(screen.queryByText(/no maps yet/i)).toBeNull()
    await waitFor(() => expect(screen.getByText(/Jolly Pelican/)).toBeTruthy())
  })

  it('says so plainly when the table has been shown none', async () => {
    vi.resetModules()
    vi.doMock('@/lib/api', () => ({ tableAPI: { maps: async () => ({ maps: [] }) } }))
    const { default: Empty } = await import('@/app/c/[campaign]/maps/page')
    render(<Empty />)
    // An empty room and a broken room must never look alike.
    await waitFor(() => expect(screen.getByText(/no maps yet/i)).toBeTruthy())
  })
})
