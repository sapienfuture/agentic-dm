// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { AGE, AGE_VALUES } from '@/components/solo/__tests__/fixtures'

vi.mock('next/navigation', () => ({ useParams: () => ({ campaign: 'camp' }) }))
vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      whoami: async () => ({ identified: false, role: '', reader: '' }),
      characters: async () => ({ characters: [{ id: 'Tess', active: true, mine: true }] }),
      character: async () => ({ id: 'Tess', vitals: AGE_VALUES }),
    },
  }
})
vi.mock('@/lib/solo', async (orig) => {
  const real = await orig<typeof import('@/lib/solo')>()
  return {
    ...real,
    systemOf: async () => AGE,
    soloAPI: {
      ...real.soloAPI,
      start: async () => ({
        session: { id: 's1', campaign: 'camp', pc: 'Tess', name: '', started_at: '' },
        events: [], battle: { round: 2, escalation: 1 }, pending: [],
      }),
    },
  }
})

import SoloPage from '@/app/c/[campaign]/solo/page'

describe('the solo page', () => {
  it('opens a session, draws the sheet and shows the escalation die', async () => {
    render(<SoloPage />)
    await waitFor(() => expect(screen.getByLabelText('Hit points')).toBeTruthy())
    expect((screen.getByLabelText('Hit points') as HTMLInputElement).value).toBe('14')
    expect(screen.getByText(/Escalation die: 1/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Roll' })).toBeTruthy()
  })
})
