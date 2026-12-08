// @vitest-environment jsdom
/**
 * The dossier every Cast card opens, and the mark that may never appear on it.
 * `named_by_book` reaches players, so the `runs === true` gate on `◇ INVENTED`
 * is held here, for the prose as well as the glyph.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { EntityRead, Whoami } from '@/lib/api'

let seat: Whoami = { identified: true, role: 'player', reader: 'kira' }

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      whoami: async () => seat,
      portraits: async () => ({ portraits: [] }),
      revealed: async () => ({ revealed: [] }),
      assetURL: (id: string) => `https://assets.test/${id}`,
    },
  }
})

import { EntityProfile } from '@/components/product/EntityProfile'

/** A revealed, canon-plane figure the book never names. */
function entity(over: Partial<EntityRead> = {}): EntityRead {
  return {
    entity_id: 'e-side-room',
    name: 'Side Room 2',
    kind: 'place',
    plane: 'canon',
    named_by_book: false,
    role: null,
    invented: [],
    labels: ['Place'],
    own_section: null,
    named_in: [],
    connections: [],
    ...over,
  }
}

const PROSE = /No section of the book says this name/

describe('the invented mark on a dossier', () => {
  beforeEach(() => {
    seat = { identified: true, role: 'player', reader: 'kira' }
  })

  it('is never shown to a player, in either the mark or the prose', async () => {
    render(<EntityProfile entity={entity()} campaign="p13-home" />)
    // Waits for the seat, so this cannot pass on the in-flight state.
    await waitFor(() => expect(screen.getByText(/BOOK/)).toBeTruthy())
    expect(screen.queryByText(/INVENTED/)).toBeNull()
    expect(screen.queryByText('◇', { exact: false })).toBeNull()
    expect(screen.queryByText(PROSE)).toBeNull()
    expect(screen.queryByText('not named in the book')).toBeNull()
  })

  it('is shown to the DM, who is who it is addressed to', async () => {
    seat = { identified: true, role: 'dm', reader: 'chris' }
    render(<EntityProfile entity={entity()} campaign="p13-home" />)
    await waitFor(() => expect(screen.getAllByText(/INVENTED/).length).toBe(2))
    expect(screen.getByText(PROSE)).toBeTruthy()
    expect(screen.getByText('not named in the book')).toBeTruthy()
  })

  it('shows a player nothing while the seat is still unknown', async () => {
    // `null` means "not known yet"; a mark must not flash for a frame.
    let answer: (who: Whoami) => void = () => {}
    const held = new Promise<Whoami>((resolve) => {
      answer = resolve
    })
    const api = await import('@/lib/api')
    const whoami = vi
      .spyOn(api.tableAPI, 'whoami')
      .mockImplementation(() => held)

    render(<EntityProfile entity={entity()} campaign="p13-home" />)
    expect(screen.queryByText(/INVENTED/)).toBeNull()
    expect(screen.queryByText(PROSE)).toBeNull()

    answer({ identified: true, role: 'dm', reader: 'chris' })
    await waitFor(() => expect(screen.getAllByText(/INVENTED/).length).toBe(2))
    whoami.mockRestore()
  })
})
