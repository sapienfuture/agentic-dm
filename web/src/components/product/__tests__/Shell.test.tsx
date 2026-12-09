// @vitest-environment jsdom
/**
 * Which chair you are in decides which product you see. Both chairs are
 * tested, and the DM's nav in full and in order, hrefs included.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Whoami } from '@/lib/api'

let seat: Whoami = { identified: true, role: 'player', reader: 'kira' }
//: When set, the role lookup fails as it does with the backend down.
let unreachable = false

vi.mock('@/lib/api', () => ({
  auth: { load: () => {}, onRefused: () => {} },
  // `ask` is never reached here; mocked so a future submitting test fails on
  // its assertion, not on an undefined function.
  tableAPI: {
    whoami: async () => {
      if (unreachable) throw new Error('Failed to fetch')
      return seat
    },
    ask: async () => ({ passages: [], anchors: [], why: '' }),
  },
}))

import { Shell } from '@/components/product/Shell'

describe('the player nav', () => {
  beforeEach(() => {
    seat = { identified: true, role: 'player', reader: 'kira' }
  })

  it('is the six rooms', async () => {
    render(<Shell campaign="p13-home" section="tonight"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Tonight')).toBeTruthy())
    for (const room of ['Tonight', 'Character', 'Party', 'Cast', 'Journal', 'Maps']) {
      expect(screen.getByText(room)).toBeTruthy()
    }
  })

  it('offers the Character room, and it goes to the character route', async () => {
    // The live state is the room (2026-09-10 spec), so the door exists.
    render(<Shell campaign="p13-home" section="tonight"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Character')).toBeTruthy())
    expect(screen.getByText('Character').getAttribute('href')).toBe(
      '/c/p13-home/character',
    )
  })

  it('shows a player none of the DM rooms and no Lab', async () => {
    render(<Shell campaign="p13-home" section="tonight"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Tonight')).toBeTruthy())
    for (const dmOnly of ['Prep', 'Library', 'Play', 'Told', 'Setup', 'Lab']) {
      expect(screen.queryByText(dmOnly)).toBeNull()
    }
  })

  // Tabs must sit in their own scrolling container, not the header, so a narrow
  // phone scrolls the tabs sideways. jsdom does no layout, so only the shape is pinned.
  it('puts all six rooms inside one container that can scroll on its own, not the page', async () => {
    render(<Shell campaign="p13-home" section="tonight"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Tonight')).toBeTruthy())
    const nav = screen.getByText('Tonight').closest('nav')
    expect(nav).toBeTruthy()
    expect(nav?.className).toContain('overflow-x-auto')
    expect(nav?.className).toContain('min-w-0')
    for (const room of ['Tonight', 'Character', 'Party', 'Cast', 'Journal', 'Maps']) {
      expect(nav?.contains(screen.getByText(room))).toBe(true)
    }
  })
})

describe('when the role cannot be looked up', () => {
  beforeEach(() => {
    unreachable = true
  })
  afterEach(() => {
    unreachable = false
  })

  // Seen in the first design review: with the backend down, the DM's Solo
  // screen showed the player's six rooms, as if the chair had changed.
  it("shows neither chair's rooms, and still names the campaign", async () => {
    render(<Shell campaign="p13-home" section="solo"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('p13-home')).toBeTruthy())
    for (const room of ['Tonight', 'Character', 'Cast', 'Journal', 'Maps',
      'Prep', 'Library', 'Play', 'Solo', 'Told', 'Setup', 'Lab']) {
      expect(screen.queryByText(room), room).toBeNull()
    }
  })
})

describe('the DM nav', () => {
  beforeEach(() => {
    seat = { identified: true, role: 'dm', reader: 'chris' }
  })

  it('is eight rooms and the Lab, in that order and at those addresses', async () => {
    render(<Shell campaign="p13-home" section="prep"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Prep')).toBeTruthy())

    const wanted: [string, string][] = [
      ['Prep', '/c/p13-home'],
      ['Log', '/c/p13-home/log'],
      ['Party', '/c/p13-home/party'],
      ['Library', '/c/p13-home/library'],
      ['Play', '/c/p13-home/play'],
      ['Solo', '/c/p13-home/solo'],
      ['Told', '/c/p13-home/told'],
      ['Setup', '/c/p13-home/settings'],
      ['Lab', '/lab'],
    ]
    for (const [label, href] of wanted) {
      expect(screen.getByRole('link', { name: label }).getAttribute('href')).toBe(href)
    }

    // In order. 'Table' is the masthead link and leads the row.
    const order = screen
      .getAllByRole('link')
      .map((link) => link.textContent)
    expect(order).toEqual(['Table', ...wanted.map(([label]) => label)])
  })

  it('marks the room you are in, and only that one', async () => {
    render(<Shell campaign="p13-home" section="library"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Library')).toBeTruthy())
    // The selected tab gains weight too (`CHROME.selected`), legible without colour.
    expect(screen.getByText('Library').className).toContain('chrome-selected')
    expect(screen.getByText('Prep').className).not.toContain('chrome-selected')
  })

  it('offers the DM none of the player-only labels', async () => {
    render(<Shell campaign="p13-home" section="prep"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Prep')).toBeTruthy())
    // Player names: 'Tonight' and 'Cast' for rooms a DM reaches otherwise,
    // 'Journal' for Log, 'Maps' for what a DM reaches through Play.
    for (const playerOnly of ['Tonight', 'Cast', 'Journal', 'Maps']) {
      expect(screen.queryByText(playerOnly)).toBeNull()
    }
  })

  // One nav for both chairs: the DM's room tabs share the scrolling container;
  // 'Table' and 'Lab' stay outside it, always visible.
  it('puts the seven DM tabs in the same scrolling container the player gets', async () => {
    render(<Shell campaign="p13-home" section="prep"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Prep')).toBeTruthy())
    const nav = screen.getByText('Prep').closest('nav')
    expect(nav).toBeTruthy()
    expect(nav?.className).toContain('overflow-x-auto')
    for (const room of ['Prep', 'Log', 'Party', 'Library', 'Play', 'Told', 'Setup']) {
      expect(nav?.contains(screen.getByText(room))).toBe(true)
    }
    expect(nav?.contains(screen.getByText('Table'))).toBe(false)
    expect(nav?.contains(screen.getByText('Lab'))).toBe(false)
  })
})

// The ask box must be reachable from every screen `Shell` wraps: a claim about
// `Shell`, not `AskOverlay`.
describe('the ask box, as a gesture over every room', () => {
  beforeEach(() => {
    seat = { identified: true, role: 'player', reader: 'kira' }
  })

  it('opens over whatever room is on screen when the gesture is made', async () => {
    render(<Shell campaign="p13-home" section="tonight"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Tonight')).toBeTruthy())
    // Not mounted until asked for -- the frame carries the listener, not a panel.
    expect(screen.queryByPlaceholderText(/burgomaster/)).toBeNull()

    fireEvent.keyDown(window, { key: 'k', metaKey: true })

    // The real `WhatWeKnow`: `Shell` must reach the actual box.
    expect(screen.getByPlaceholderText(/burgomaster/)).toBeTruthy()
    expect(screen.getByText(/quoted, not generated/i)).toBeTruthy()
  })

  it('gives a DM the same gesture', async () => {
    seat = { identified: true, role: 'dm', reader: 'chris' }
    render(<Shell campaign="p13-home" section="prep"><div /></Shell>)
    await waitFor(() => expect(screen.getByText('Prep')).toBeTruthy())
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(screen.getByPlaceholderText(/burgomaster/)).toBeTruthy()
  })

  it('mounts nothing without a campaign, because there is nothing to ask about', () => {
    // Frames with no slug have no table to search, so no ask box.
    render(<Shell section="prep"><div /></Shell>)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(screen.queryByPlaceholderText(/burgomaster/)).toBeNull()
  })
})
