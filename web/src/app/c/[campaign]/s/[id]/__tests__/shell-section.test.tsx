// @vitest-environment jsdom
/**
 * Which nav tab lights up under a scene, from a DM's chair or a player's
 * (`log` for players; in-flight `null` lands on the narrower tab). Its own
 * file because it mocks `Shell` with a probe, which `page.test.tsx` cannot.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p13-home', id: 'cos%3Athe-thing' }),
  useRouter: () => ({ push: vi.fn() }),
}))

let runs: boolean | null = null
vi.mock('@/lib/role', () => ({ useRuns: () => runs }))

vi.mock('@/components/product/Shell', () => ({
  Shell: ({
    section,
    children,
  }: {
    section?: string
    children: React.ReactNode
  }) => (
    <div data-testid="shell" data-section={section}>
      {children}
    </div>
  ),
}))

// The section fetch fails on purpose: the tab is decided before the scene arrives.
vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    labAPI: {
      ...real.labAPI,
      section: vi.fn().mockRejectedValue(new Error('404')),
    },
    tableAPI: {
      ...real.tableAPI,
      whoami: vi.fn().mockResolvedValue({ reader: '', role: '', identified: false }),
      revealed: vi.fn().mockResolvedValue({ revealed: [] }),
    },
  }
})

import SectionPage from '@/app/c/[campaign]/s/[id]/page'

describe('the section a scene page hands its own Shell', () => {
  it('keeps the DM on the Library tab', async () => {
    runs = true
    render(<SectionPage />)
    await waitFor(() =>
      expect(screen.getByTestId('shell').dataset.section).toBe('library'),
    )
  })

  it('gives a non-DM the Journal tab, which is the room they came from', async () => {
    runs = false
    render(<SectionPage />)
    await waitFor(() =>
      expect(screen.getByTestId('shell').dataset.section).toBe('log'),
    )
  })

  it('lands an unresolved seat on the Journal, not on the DM tab', () => {
    runs = null
    render(<SectionPage />)
    expect(screen.getByTestId('shell').dataset.section).toBe('log')
  })
})
