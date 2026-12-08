// @vitest-environment jsdom
/**
 * The room you open on a Thursday. Fixtures are `Partial<T>` over real types,
 * so an API rename breaks the suite. Pins one list of sittings over one fetch,
 * and every tile a door.
 */
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CharacterRow, Held, LogNight, MapRow, SessionRow, Sitting, Whoami } from '@/lib/api'

let sittingRows: Sitting[] = []
let sessionRows: SessionRow[] = []
let logRows: LogNight[] = []
let heldRows: Held[] = []
let mapRows: MapRow[] = []
let characterRows: CharacterRow[] = []
let sittingCalls = 0

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      sittings: async () => {
        sittingCalls += 1
        return { sittings: sittingRows }
      },
      sessions: async () => ({ sessions: sessionRows }),
      log: async () => ({ log: logRows }),
      inventory: async () => ({ held: heldRows }),
      maps: async () => ({ maps: mapRows }),
      characters: async () => ({ characters: characterRows }),
    },
  }
})

import { Tonight } from '@/components/product/Tonight'

function sitting(over: Partial<Sitting> = {}): Sitting {
  return {
    id: 's1',
    on: 'Thursday Sep 11, 7pm',
    note: 'Back aboard the Jolly Pelican.',
    yes: 0,
    no: 0,
    maybe: 0,
    mine: '',
    seated: 5,
    unanswered: 5,
    ...over,
  }
}

function session(over: Partial<SessionRow> = {}): SessionRow {
  return {
    id: 'hb:p:session-5',
    number: 5,
    title: 'Ice and iron',
    status: 'played',
    held_on: '',
    planned: 0,
    covered: 0,
    ...over,
  }
}

function night(over: Partial<LogNight> = {}): LogNight {
  return { number: 5, title: 'Ice and iron', held_on: '', learned: [], ...over }
}

function held(over: Partial<Held> = {}): Held {
  return {
    item_id: 'i1',
    name: 'wheel-lock key',
    plane: 'book',
    since_session: 's4',
    note: '',
    holder: 'the party',
    ...over,
  }
}

function map(over: Partial<MapRow> = {}): MapRow {
  return {
    id: 'm1',
    name: 'The Jolly Pelican',
    place_id: '',
    place: '',
    asset_id: '',
    origin: '',
    ...over,
  }
}

const PLAYER: Whoami = { identified: true, role: 'player', reader: 'kira' }

function href(name: string | RegExp): string | null {
  return screen.getByRole('link', { name }).getAttribute('href')
}

describe('Tonight', () => {
  beforeEach(() => {
    sittingCalls = 0
    sittingRows = [sitting()]
    sessionRows = [session(), session({ id: 'hb:p:session-4', number: 4, title: 'The Silence breaks' })]
    logRows = [night()]
    heldRows = [held()]
    mapRows = [map()]
    characterRows = []
  })

  it('shows each evening exactly once, with the DM note that used to sit above it', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getAllByText(/Thursday Sep 11/).length).toBe(1))
    expect(screen.getByText('Back aboard the Jolly Pelican.')).toBeTruthy()
  })

  it('asks for the sittings once, not once per list', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getByText(/Thursday Sep 11/)).toBeTruthy())
    expect(sittingCalls).toBe(1)
  })

  it('puts the RSVP buttons on the evening they answer', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getByText(/Thursday Sep 11/)).toBeTruthy())
    for (const answer of ['yes', 'maybe', 'no']) {
      expect(screen.getByRole('button', { name: answer })).toBeTruthy()
    }
  })

  it('links a learned name to the thing itself, scene and figure apart', async () => {
    logRows = [
      night({
        learned: [
          { id: 'hb:p:scene-3', name: 'The old bonewright', kind: 'scene', plane: 'campaign' },
          { id: 'e-ireena', name: 'Ireena', kind: 'who', plane: 'canon' },
        ],
      }),
    ]
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await screen.findByText('Ireena')
    expect(href('Ireena')).toBe('/c/p13-home/e/e-ireena')
    expect(href('The old bonewright')).toBe('/c/p13-home/s/hb%3Ap%3Ascene-3')
  })

  it('links each trail row to that night in the Journal', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    // Found by role: "Ice and iron" is also the "Last time" heading.
    await screen.findByText('The Silence breaks')
    expect(href(/Ice and iron/)).toBe('/c/p13-home/log#session-5')
    expect(href(/The Silence breaks/)).toBe('/c/p13-home/log#session-4')
  })

  it('links each map to the map', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await screen.findByText('The Jolly Pelican')
    expect(href('The Jolly Pelican')).toBe('/c/p13-home/m/m1')
  })

  it('shows what the party is carrying', async () => {
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getByText('wheel-lock key')).toBeTruthy())
  })

  it('mints no hit points of its own', async () => {
    // No endpoint returns HP, so this pins only that the room adds no HP
    // column of its own filled with a placeholder.
    const { container } = render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getByText(/Thursday Sep 11/)).toBeTruthy())
    expect(container.textContent).not.toMatch(/\bHP\b/)
    expect(container.textContent).not.toMatch(/hit points/i)
  })

  it('says so when no evening is on the table', async () => {
    sittingRows = []
    render(<Tonight campaign="p13-home" who={PLAYER} />)
    await waitFor(() => expect(screen.getByText('No evenings on the table.')).toBeTruthy())
  })

  it('carries your character in the rail, as a door to the room', async () => {
    characterRows = [{
      id: 'hb:p:vex', name: 'Vex', player: 'kira', active: true, mine: true,
      vitals: { hp_current: 20, hp_max: 27, temp: 0, hit_dice_left: 3,
                saves_ok: 0, saves_fail: 0, conditions: [], notes: '' },
    }]
    render(<Tonight campaign="p13-home" who={null} />)
    await waitFor(() => expect(screen.getByText('Vex')).toBeTruthy())
    expect(screen.getByText('20 / 27 HP')).toBeTruthy()
    expect(screen.getByText('Vex').closest('a')?.getAttribute('href')).toBe(
      '/c/p13-home/character',
    )
  })

  it('offers the door even before a character exists', async () => {
    render(<Tonight campaign="p13-home" who={null} />)
    await waitFor(() =>
      expect(screen.getByText(/make your character/i)).toBeTruthy())
    expect(
      screen.getByText(/make your character/i).closest('a')?.getAttribute('href'),
    ).toBe('/c/p13-home/character')
  })
})
