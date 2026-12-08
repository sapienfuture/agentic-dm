// @vitest-environment jsdom
/**
 * The shared memory, reachable from wherever you are.
 */
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

// A real input and button, not a bare div, so focus and the Tab trap can be
// exercised; only `WhatWeKnow`'s shape is needed here.
vi.mock('@/components/product/WhatWeKnow', () => ({
  WhatWeKnow: () => (
    <div>
      what we know panel
      <input aria-label="ask" />
      <button>look it up</button>
    </div>
  ),
}))

import { AskOverlay } from '@/components/product/AskOverlay'

describe('the ask overlay', () => {
  it('is closed until asked for', () => {
    render(<AskOverlay campaign="p13-home" />)
    expect(screen.queryByText('what we know panel')).toBeNull()
  })

  it('opens on its keyboard gesture and closes on escape', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(screen.getByText('what we know panel')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByText('what we know panel')).toBeNull()
  })

  it('also opens on ctrl, because not every table is on a Mac', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(screen.getByText('what we know panel')).toBeTruthy()
  })

  it('says it quotes rather than generates', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    // The panel's own promise: /api/table/ask has no model in the loop.
    expect(screen.getByText(/quoted, not generated/i)).toBeTruthy()
  })

  // The panel is a labelled modal dialog, so a screen reader knows it opened.
  it('announces itself as a labelled dialog', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const dialog = screen.getByRole('dialog', { name: /what we know/i })
    expect(dialog.getAttribute('aria-modal')).toBe('true')
  })

  // `⌘K` moves focus into the panel.
  it('moves focus into the question input on open', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(document.activeElement).toBe(screen.getByLabelText('ask'))
  })

  // Closing returns focus to the opener.
  it('returns focus to whatever opened it, on close', () => {
    render(
      <div>
        <button>opener</button>
        <AskOverlay campaign="p13-home" />
      </div>,
    )
    const opener = screen.getByRole('button', { name: 'opener' })
    opener.focus()
    expect(document.activeElement).toBe(opener)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    expect(document.activeElement).not.toBe(opener)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(document.activeElement).toBe(opener)
  })

  // Tab wraps inside the panel rather than walking into the room behind.
  it('traps Tab within the panel instead of leaking to the page behind it', () => {
    render(<AskOverlay campaign="p13-home" />)
    fireEvent.keyDown(window, { key: 'k', metaKey: true })
    const dialog = screen.getByRole('dialog')
    const close = screen.getByRole('button', { name: 'close' })
    close.focus()
    expect(document.activeElement).toBe(close)
    fireEvent.keyDown(dialog, { key: 'Tab' })
    // Exercise the reverse wrap, which does not depend on how many focusable
    // elements sit in between.
    const focusable = dialog.querySelectorAll('a[href], button, input, textarea, select')
    const first = focusable[0] as HTMLElement
    const last = focusable[focusable.length - 1] as HTMLElement
    last.focus()
    fireEvent.keyDown(dialog, { key: 'Tab' })
    expect(document.activeElement).toBe(first)
    first.focus()
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(last)
  })
})
