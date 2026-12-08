// @vitest-environment jsdom
/**
 * Told: "You have told them nothing yet." must not render when the `revealed()`
 * load failed (gated on `!failed`).
 */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p13-home' }),
}))

vi.mock('@/components/product/Shell', () => ({
  Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      revealed: vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
      search: vi.fn(async () => ({ found: [] })),
    },
  }
})

import ToldPage from '@/app/c/[campaign]/told/page'

describe('Told, when the load failed', () => {
  it('does not say nothing has been told -- it says the request failed', async () => {
    render(<ToldPage />)
    await screen.findByText(/couldn.t reach the table/i)
    expect(screen.queryByText('You have told them nothing yet.')).toBeNull()
    expect(screen.queryByText(/TypeError/)).toBeNull()
  })
})
