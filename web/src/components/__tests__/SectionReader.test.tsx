// @vitest-environment jsdom
/**
 * The name-popout inside the section reader, and the mark that may never reach
 * a player through it. `named_by_book` reaches players and `/lab` is open to
 * them, so the `runs === true` gate on `◇ INVENTED` is held here, for the prose
 * as well as the glyph.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { SectionRead, Whoami } from '@/lib/api'

let seat: Whoami = { identified: true, role: 'player', reader: 'kira' }

// Hoisted, because `vi.mock`'s factory runs before other top-level statements.
const { SECTION } = vi.hoisted(() => ({
  SECTION: {
    section_id: 'cos:the-thing',
    describes: null,
    heading: 'The Thing',
    text: 'They pass through Side Room 2 on the way down.',
    plane: 'canon',
    kind: null,
    chapter: 'Chapter One',
    from_canon: [],
    from_yours: [],
    from_context: [],
    invented: [],
    edited: null,
    cites: [],
    connections: [],
    mentions: [
      {
        entity_id: 'e-side-room',
        name: 'Side Room 2',
        kind: null,
        plane: 'canon',
        surface: 'Side Room 2',
      },
    ],
  } satisfies SectionRead,
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      whoami: async () => seat,
    },
    labAPI: {
      ...real.labAPI,
      section: vi.fn().mockResolvedValue(SECTION),
      entity: vi.fn().mockResolvedValue({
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
      }),
    },
  }
})

import { SectionReader } from '@/components/SectionReader'

const PROSE = /No section of the book says this name/

async function openThePopout() {
  render(
    <SectionReader
      sectionId="cos:the-thing"
      campaign="p13-home"
      onClose={() => {}}
      onJump={() => {}}
      onFocus={() => {}}
    />,
  )
  const name = await screen.findByTitle('Side Room 2')
  fireEvent.click(name)
}

describe('the invented mark on the section reader popout', () => {
  beforeEach(() => {
    seat = { identified: true, role: 'player', reader: 'kira' }
  })

  it('is never shown to a player, in either the mark or the prose', async () => {
    await openThePopout()
    // Waits for the seat, so this cannot pass on the in-flight state.
    await waitFor(() => expect(screen.getByText('The book.')).toBeTruthy())
    expect(screen.queryByText('Not named in the book.')).toBeNull()
    expect(screen.queryByText(PROSE)).toBeNull()
  })

  it('is shown to the DM, who is who it is addressed to', async () => {
    seat = { identified: true, role: 'dm', reader: 'chris' }
    await openThePopout()
    await waitFor(() => expect(screen.getByText('Not named in the book.')).toBeTruthy())
    expect(screen.getByText(PROSE)).toBeTruthy()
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

    render(
      <SectionReader
        sectionId="cos:the-thing"
        campaign="p13-home"
        onClose={() => {}}
        onJump={() => {}}
        onFocus={() => {}}
      />,
    )
    const name = await screen.findByTitle('Side Room 2')
    fireEvent.click(name)

    // The popout is open, but neither mark nor prose shows while the seat is unresolved.
    await screen.findByText('back (esc)')
    expect(screen.queryByText('Not named in the book.')).toBeNull()
    expect(screen.queryByText(PROSE)).toBeNull()

    answer({ identified: true, role: 'dm', reader: 'chris' })
    await waitFor(() => expect(screen.getByText(PROSE)).toBeTruthy())
    whoami.mockRestore()
  })
})
