// @vitest-environment jsdom
/** What the table is carrying, and who is at it. */
import { afterAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'

// One seat is email-shaped (account seat) and one a bare name (env-key);
// the roster must be right for both.
const seats = [
  { reader: 'kira@example.com', role: 'player' },
  { reader: 'chris', role: 'dm' },
]
// `holder_id` matches `tableAPI.partyId`, as every real non-DM row does;
// without it the suppressed give button would pass by accident.
const held = [
  {
    item_id: 'i1', name: 'wheel-lock key', plane: 'campaign', since_session: 's4',
    note: '', holder_id: 'hb:p13-home:the-party',
  },
]
const characterRows = [
  {
    id: 'hb:p13-home:vex', name: 'Vex', player: 'kira', active: true,
    mine: true,
    vitals: { hp_current: 20, hp_max: 27, temp: 0, hit_dice_left: 3,
              saves_ok: 0, saves_fail: 0, conditions: [], notes: '' },
  },
  {
    id: 'hb:p13-home:mira', name: 'Mira', player: 'kira', active: false,
    mine: true,
    vitals: { hp_current: 9, hp_max: 9, temp: 0, hit_dice_left: 1,
              saves_ok: 0, saves_fail: 0, conditions: [], notes: '' },
  },
]

vi.mock('next/navigation', () => ({ useParams: () => ({ campaign: 'p13-home' }) }))
vi.mock('@/components/product/Shell', () => ({
  Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))
vi.mock('@/lib/role', () => ({ useRuns: () => false }))
vi.mock('@/lib/api', () => ({
  tableAPI: {
    seats: async () => ({ seats }),
    inventory: async () => ({ held }),
    partyId: () => 'hb:p13-home:the-party',
    provenance: async () => ({ held_by: [] }),
    give: vi.fn(async () => ({})),
    drop: vi.fn(async () => ({})),
    search: vi.fn(async () => ({ found: [] })),
    // Fresh array and row objects every call: returning the same reference
    // lets React bail out of re-rendering, so refetch tests would lie. Mutate
    // `characterRows[i]` between calls to simulate another writer.
    characters: vi.fn(async () => ({
      characters: characterRows.map((c) => ({ ...c, vitals: { ...c.vitals } })),
    })),
    writeVitals: vi.fn(async () => ({ vitals: characterRows[0].vitals })),
  },
}))

import { tableAPI } from '@/lib/api'
import PartyPage from '@/app/c/[campaign]/party/page'

describe('the Party room, for a player', () => {
  // `tableAPI.drop` is one `vi.fn` for the whole file, so clear it per test.
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows who is at the table', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('kira')).toBeTruthy())
    expect(screen.getByText('chris')).toBeTruthy()
  })

  // Every player must not see teammates' email addresses.
  it('names a seat without publishing the address behind it', async () => {
    const { container } = render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('kira')).toBeTruthy())
    expect(container.textContent).not.toContain('@')
    expect(container.textContent).not.toContain('example.com')
  })

  it('groups characters under the seat that plays them, with hit points', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
    // Relational, not global: kira's characters must be inside kira's own
    // seat row (a global `getByText` misses wrong grouping).
    const kiraRow = screen.getByText('kira').closest('li')!
    // TWO CHARACTERS, ONE SEAT: both appear (spec §9).
    expect(within(kiraRow).getByText('Mira')).toBeTruthy()
    expect(within(kiraRow).getByText('Vex')).toBeTruthy()
    expect(within(kiraRow).getByText('20 / 27 HP')).toBeTruthy()
    expect(within(kiraRow).getByText('9 / 9 HP')).toBeTruthy()
    // The player gets no editor: `HpMark` belongs only to `DmParty`.
    expect(screen.queryByLabelText('hit points')).toBeNull()
    expect(screen.queryByRole('button', { name: 'save' })).toBeNull()
  })

  it('still names a seat with no character as a bare seat', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('chris')).toBeTruthy())
    // Bare means bare: chris plays nothing, so kira's characters stay out.
    const chrisRow = screen.getByText('chris').closest('li')!
    expect(within(chrisRow).queryByText('Vex')).toBeNull()
    expect(within(chrisRow).queryByText('Mira')).toBeNull()
  })

  // Every row is already the party's, so give is suppressed (a self-move
  // would erase `since_session`); assert the suppression.
  it('does not offer give on a row the party already holds -- which is every row it can show', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('wheel-lock key')).toBeTruthy())
    expect(screen.queryByRole('button', { name: 'give' })).toBeNull()
  })

  // Drop is irreversible from this chair, so it takes a second click.
  it('does not drop on the first click', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('wheel-lock key')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'drop' }))
    expect(tableAPI.drop).not.toHaveBeenCalled()
    expect(screen.getByText(/drop wheel-lock key\?/)).toBeTruthy()
  })

  it("drop is this room's only move, and confirming calls tableAPI.drop with the item and its holder", async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('wheel-lock key')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'drop' }))
    fireEvent.click(screen.getByRole('button', { name: 'yes' }))
    await waitFor(() =>
      expect(tableAPI.drop).toHaveBeenCalledWith('p13-home', 'i1', 'hb:p13-home:the-party'),
    )
  })

  it('cancelling puts the row back without dropping anything', async () => {
    render(<PartyPage />)
    await waitFor(() => expect(screen.getByText('wheel-lock key')).toBeTruthy())
    fireEvent.click(screen.getByRole('button', { name: 'drop' }))
    fireEvent.click(screen.getByRole('button', { name: 'cancel' }))
    expect(tableAPI.drop).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'drop' })).toBeTruthy()
  })
})

// Exercise the role fork itself; every test above pins `useRuns` false.
describe('the Party room, forking on the seat', () => {
  // `@/lib/role` is re-mocked per test via `doMock`; `doUnmock` restores it
  // so later tests don't inherit the last value.
  afterAll(() => {
    vi.doUnmock('@/lib/role')
  })

  it('gives the DM their own ledger when runs === true', async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)
    await waitFor(() => expect(screen.getByText('Carried')).toBeTruthy())
    expect(screen.queryByText('At the table')).toBeNull()
  })

  it('lands an unresolved (in-flight) reader on the player room, not the DM one', async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => null }))
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)
    await waitFor(() => expect(screen.getByText('At the table')).toBeTruthy())
    expect(screen.queryByText('Carried')).toBeNull()
  })

  it('lets the DM mark damage inline on a character row', async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    // The re-imported page has a fresh api mock instance; use that one.
    const { tableAPI: api } = await import('@/lib/api')
    render(<Page />)
    await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
    const row = screen.getByText('Vex').closest('li')!
    fireEvent.change(within(row).getByLabelText('hit points'),
      { target: { value: '8' } })
    fireEvent.click(within(row).getByRole('button', { name: 'save' }))
    await waitFor(() => expect(api.writeVitals).toHaveBeenCalledWith(
      'p13-home', 'hb:p13-home:vex', { hp_current: 8 }))
  })

  it('offers the DM no save button until the number actually changes', async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)
    await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
    expect(screen.queryByRole('button', { name: 'save' })).toBeNull()
  })

  // The DM gets the real address on purpose; `DmParty` must not truncate it
  // with `atTable`, or same-local-part players become indistinguishable.
  it("the DM's own roster shows the real address, never truncated to a local part", async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    const before = characterRows[0].player
    characterRows[0].player = 'qa.mail@example.com'
    try {
      const { default: Page } = await import('@/app/c/[campaign]/party/page')
      render(<Page />)
      await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
      expect(screen.getByText('qa.mail@example.com')).toBeTruthy()
      expect(screen.queryByText('qa.mail')).toBeNull()
    } finally {
      characterRows[0].player = before
    }
  })

  it("the DM's inline HP mark gets a number pad too", async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)
    await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
    const row = screen.getByText('Vex').closest('li')!
    expect(within(row).getByLabelText('hit points').getAttribute('inputmode')).toBe('numeric')
  })

  // The DM's screen refetches on focus too: a stale mark is a lost update.
  describe('refetch on focus (finding 16)', () => {
    it("picks up another writer's change to a character's HP on window focus", async () => {
      vi.resetModules()
      vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
      const { default: Page } = await import('@/app/c/[campaign]/party/page')
      render(<Page />)
      await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
      const before = characterRows[0].vitals.hp_current
      characterRows[0].vitals.hp_current = 3
      try {
        fireEvent(window, new Event('focus'))
        const row = screen.getByText('Vex').closest('li')!
        await waitFor(() =>
          expect((within(row).getByLabelText('hit points') as HTMLInputElement).value).toBe('3'))
      } finally {
        characterRows[0].vitals.hp_current = before
      }
    })

    // A DM mid-typing on one character keeps the draft when a focus refetch
    // changes another row.
    it('does not clobber a DM mark that has not been saved yet', async () => {
      vi.resetModules()
      vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
      const { default: Page } = await import('@/app/c/[campaign]/party/page')
      const { tableAPI: api } = await import('@/lib/api')
      render(<Page />)
      await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
      const row = screen.getByText('Vex').closest('li')!
      fireEvent.change(within(row).getByLabelText('hit points'), { target: { value: '5' } })
      expect(within(row).getByRole('button', { name: 'save' })).toBeTruthy()

      // `writeVitals` is shared across the file, so assert no new call.
      const writeCallsBefore = (api.writeVitals as ReturnType<typeof vi.fn>).mock.calls.length
      const callsBefore = (api.characters as ReturnType<typeof vi.fn>).mock.calls.length
      const before = characterRows[0].vitals.hp_current
      characterRows[0].vitals.hp_current = 3
      try {
        fireEvent(window, new Event('focus'))
        await waitFor(() =>
          expect((api.characters as ReturnType<typeof vi.fn>).mock.calls.length)
            .toBeGreaterThan(callsBefore))
        await waitFor(() => expect(screen.getByText('Mira')).toBeTruthy())
        expect((within(row).getByLabelText('hit points') as HTMLInputElement).value).toBe('5')
        expect(within(row).getByRole('button', { name: 'save' })).toBeTruthy()
        expect((api.writeVitals as ReturnType<typeof vi.fn>).mock.calls.length)
          .toBe(writeCallsBefore)
      } finally {
        characterRows[0].vitals.hp_current = before
      }
    })
  })
})

// With the backend unreachable, the room must not also claim the empty
// states ("Nobody has a seat...", "carrying nothing"): both would be false.
describe('the Party room, when the table failed to load', () => {
  afterAll(() => {
    vi.doUnmock('@/lib/api')
    vi.doUnmock('@/lib/role')
  })

  it("does not tell a player their table is empty when the load rejected -- it says the request failed", async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => false }))
    vi.doMock('@/lib/api', async (orig) => {
      const real = await orig<typeof import('@/lib/api')>()
      return {
        describeFailure: real.describeFailure,
        tableAPI: {
          seats: vi.fn(async () => { throw new TypeError('Failed to fetch') }),
          inventory: vi.fn(async () => { throw new TypeError('Failed to fetch') }),
          characters: vi.fn(async () => { throw new TypeError('Failed to fetch') }),
          partyId: () => 'hb:p13-home:the-party',
          give: vi.fn(async () => ({})),
          drop: vi.fn(async () => ({})),
        },
      }
    })
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)

    await waitFor(() =>
      expect(screen.getByText(/couldn.t reach the table/i)).toBeTruthy(),
    )
    // The false sentences must be absent, not merely outnumbered.
    expect(screen.queryByText('Nobody has a seat at this table yet.')).toBeNull()
    expect(screen.queryByText('The party is carrying nothing.')).toBeNull()
    // And not the raw JS type name either.
    expect(screen.queryByText(/TypeError/)).toBeNull()
  })

  it("does the same for the DM's own ledger", async () => {
    vi.resetModules()
    vi.doMock('@/lib/role', () => ({ useRuns: () => true }))
    vi.doMock('@/lib/api', async (orig) => {
      const real = await orig<typeof import('@/lib/api')>()
      return {
        describeFailure: real.describeFailure,
        tableAPI: {
          inventory: vi.fn(async () => { throw new TypeError('Failed to fetch') }),
          characters: vi.fn(async () => { throw new TypeError('Failed to fetch') }),
          partyId: () => 'hb:p13-home:the-party',
          give: vi.fn(async () => ({})),
          writeVitals: vi.fn(async () => ({})),
        },
      }
    })
    const { default: Page } = await import('@/app/c/[campaign]/party/page')
    render(<Page />)

    await waitFor(() =>
      expect(screen.getByText(/couldn.t reach the table/i)).toBeTruthy(),
    )
    expect(screen.queryByText('No characters yet.')).toBeNull()
    expect(screen.queryByText('Nobody is carrying anything.')).toBeNull()
    expect(screen.queryByText(/TypeError/)).toBeNull()
  })
})
