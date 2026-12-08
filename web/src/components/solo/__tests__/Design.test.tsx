// @vitest-environment jsdom
/**
 * The Solo screen against DESIGN.md §3, §6 and §8 (Target), as the first design
 * review scored it: one gold primary action, chrome-row dice at touch height,
 * numbers in mono, game moments by size and weight in ink, and the DM's voice:
 * story plain, a quoted rule the backend verified as a book block.
 */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { SoloEvent } from '@/lib/solo'
import { DiceTray } from '../DiceTray'
import { EscalationBar } from '../EscalationBar'
import { RollLine } from '../EventViews'
import { SheetPanel } from '../SheetPanel'
import { SoloChat } from '../SoloChat'
import { AGE, AGE_VALUES } from './fixtures'

/** Any hue: the four sources and gold. A game moment may carry none. */
const HUE = /\b(?:text|bg|border)-(?:book|yours|table|invented|chrome)\b/

const props = { labels: {}, onSend: vi.fn(), onAccept: vi.fn(), onReject: vi.fn(), busy: false }

const roll = (value: number, critical: boolean): Extract<SoloEvent, { kind: 'roll' }> => ({
  kind: 'roll', id: 'r1', seq: 2, at: 't', who: 'tray', expression: '1d20+7', modifier: 7,
  total: value + 7, critical, reason: 'attack', dice: [{ sides: 20, value, kept: true }],
})

describe('hierarchy: one gold primary action', () => {
  it('Send is the chrome-filled action, with a ground-coloured label', () => {
    render(<SoloChat events={[]} {...props} />)
    const send = screen.getByRole('button', { name: 'Send' })
    expect(send.className).toMatch(/\bbg-chrome\b/)
    expect(send.className).toMatch(/\btext-ground\b/)
  })

  it('the dice are chrome rows at touch height, not boxed buttons, and not gold', () => {
    render(<DiceTray onRoll={vi.fn()} />)
    for (const name of ['Roll', 'd20', 'd6', 'd8', 'd10', 'd12', 'd4']) {
      const button = screen.getByRole('button', { name })
      expect(button.className, name).toMatch(/\bchrome-row\b/)
      expect(button.className, name).toMatch(/\bmin-h-11\b/)
      expect(button.className, name).not.toMatch(/\bborder\b/)
      expect(button.className, name).not.toMatch(HUE)
    }
  })
})

describe('numbers and game moments: size and weight, in ink', () => {
  it('a roll total is mono and tabular', () => {
    render(<RollLine roll={roll(12, false)} />)
    const total = screen.getByText('19')
    expect(total.className).toMatch(/\bfont-mono\b/)
    expect(total.className).toMatch(/\btabular-nums\b/)
  })

  it('a natural 20 is a larger numeral with its label, and no hue', () => {
    const { container } = render(<RollLine roll={roll(20, true)} />)
    const label = screen.getByText('NATURAL 20 · CRIT')
    expect(label.className).toMatch(/\blabel\b/)
    const total = screen.getByText('27')
    expect(total.className).toMatch(/\btext-title\b/)
    expect(container.innerHTML).not.toMatch(HUE)
  })

  it('a critical that is not a natural 20 says crit, not natural 20', () => {
    render(<RollLine roll={roll(19, true)} />)
    expect(screen.getByText('CRIT')).toBeTruthy()
    expect(screen.queryByText(/NATURAL 20/)).toBeNull()
  })

  it('the escalation die is a large bordered mono numeral in ink', () => {
    const { container } = render(<EscalationBar battle={{ round: 3, escalation: 2 }} />)
    const die = container.querySelector('[data-die]') as HTMLElement
    expect(die.textContent).toBe('2')
    expect(die.className).toMatch(/\bfont-mono\b/)
    expect(die.className).toMatch(/\btext-title\b/)
    expect(die.className).toMatch(/\bborder-2\b/)
    expect(die.className).toMatch(/\bborder-ink\b/)
    expect(container.innerHTML).not.toMatch(HUE)
  })

  it('whole-number sheet fields are set in mono, tabular', () => {
    render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={vi.fn()} />)
    const hp = screen.getByLabelText('Hit points')
    expect(hp.className).toMatch(/\bfont-mono\b/)
    expect(hp.className).toMatch(/\btabular-nums\b/)
  })
})

describe("the DM's voice (§6)", () => {
  const CITE = '13a2e-hh:combat/escalation-die'
  // The model's words, typed with a plain hyphen; the book's own slice has its dash.
  const QUOTED =
    'You brace and leap. "Each round after the first - the escalation die rises by one." ' +
    `[${CITE}] Your boots find the ledge.`
  const VERIFIED = [{
    cite: [CITE],
    quote: 'Each round after the first - the escalation die rises by one.',
    slice: 'Each round after the first \u2014 the escalation die rises by one.',
  }]

  const turn = (reply: string, quotes?: typeof VERIFIED): SoloEvent => ({
    kind: 'turn', id: 't1', seq: 1, at: 't', player: 'I jump the gap', reply,
    replied_at: 't', checks: [], quotes,
  })

  it('a quote the server verified is a book block: glyph, word, citation, serif', () => {
    render(<SoloChat events={[turn(QUOTED, VERIFIED)]} {...props} />)
    const words = screen.getByText(/the escalation die rises by one/)
    expect(words.className).toMatch(/\bfont-serif\b/)
    const block = words.closest('[data-source="book"]') as HTMLElement
    expect(block).toBeTruthy()
    expect(block.className).toMatch(/\bborder-book\b/)
    expect(block.textContent).toMatch(/§\s+BOOK/)
    expect(block.textContent).toContain(CITE)
  })

  it("the block shows the book's own slice, never the model's typing of it", () => {
    render(<SoloChat events={[turn(QUOTED, VERIFIED)]} {...props} />)
    expect(screen.getByText(/the escalation die rises by one/).textContent).toBe(VERIFIED[0].slice)
  })

  it('the story around it stays plain prose, never marked invented', () => {
    const { container } = render(<SoloChat events={[turn(QUOTED, VERIFIED)]} {...props} />)
    const story = screen.getByText(/You brace and leap\./)
    expect(story.className).toMatch(/\btext-body\b/)
    expect(story.closest('[data-source]')).toBeNull()
    expect(screen.getByText(/Your boots find the ledge\./).closest('[data-source]')).toBeNull()
    expect(container.textContent).not.toMatch(/INVENTED/)
  })

  it('a cited quote with no verified slice is not the book, even with no flags', () => {
    // A section only shown, never looked up, raises no finding; nor does an old
    // turn from before quotes were sent. Absence of a flag is not verification.
    for (const quotes of [undefined, []]) {
      const { container, unmount } = render(<SoloChat events={[turn(QUOTED, quotes)]} {...props} />)
      expect(container.querySelector('[data-source="book"]')).toBeNull()
      unmount()
    }
  })

  it('a verified slice for another citation does not mark this quote', () => {
    const elsewhere = [{ ...VERIFIED[0], cite: ['13a2e-hh:combat/other'] }]
    const { container } = render(<SoloChat events={[turn(QUOTED, elsewhere)]} {...props} />)
    expect(container.querySelector('[data-source="book"]')).toBeNull()
  })

  it('a bracket naming more ids still matches, and the block names only the verified one', () => {
    const reply = `"${VERIFIED[0].quote}" [${CITE}; 13a2e-hh:combat/rounds]`
    render(<SoloChat events={[turn(reply, VERIFIED)]} {...props} />)
    const block = screen.getByText(/the escalation die rises by one/).closest('[data-source="book"]')
    expect(block?.textContent).toContain(CITE)
    expect(block?.textContent).not.toContain('combat/rounds')
  })

  it('a reply with no quoted rule is one plain paragraph', () => {
    const { container } = render(<SoloChat events={[turn('The goblin flees.')]} {...props} />)
    expect(container.querySelector('[data-source]')).toBeNull()
    expect(screen.getByText('The goblin flees.').className).toMatch(/\btext-body\b/)
  })
})

describe('rulings and status, from the server only', () => {
  const RULING = { ruling: 'Jumping the gap is a hard check (DC 20).', reason: 'no rule covers it' }
  const ruled = (rulings?: typeof RULING[], reply = 'You gather yourself.'): SoloEvent => ({
    kind: 'turn', id: 't1', seq: 1, at: 't', player: 'I leap', reply,
    replied_at: 't', checks: [], rulings,
  })

  it('a ruling the GM recorded is an invented block: glyph, word, dashed edge, closing line', () => {
    render(<SoloChat events={[ruled([RULING])]} {...props} />)
    const words = screen.getByText(RULING.ruling)
    const block = words.closest('[data-source="invented"]') as HTMLElement
    expect(block).toBeTruthy()
    expect(block.className).toMatch(/\bborder-dashed\b/)
    expect(block.className).toMatch(/\bborder-invented\b/)
    expect(block.textContent).toMatch(/◇\s+INVENTED/)
    expect(block.textContent).toMatch(/invented: nothing stands behind this\./)
    expect(words.className).not.toMatch(/\bfont-serif\b/)
  })

  it('the story is never inside the ruling', () => {
    render(<SoloChat events={[ruled([RULING])]} {...props} />)
    expect(screen.getByText('You gather yourself.').closest('[data-source]')).toBeNull()
  })

  it('a reply that states a DC with no recorded ruling is not marked', () => {
    const plain = ruled(undefined, 'That is a DC 20 check.')
    const { container } = render(<SoloChat events={[plain]} {...props} />)
    expect(container.querySelector('[data-source]')).toBeNull()
  })

  it('a status label shows as ⚠ and the word, in ink, never a hue', () => {
    const { container } = render(
      <SheetPanel system={AGE} values={AGE_VALUES} labels={['staggered']} onEdit={vi.fn()} />)
    const label = screen.getByText('⚠ STAGGERED')
    expect(label.className).toMatch(/\btext-ink\b/)
    expect(container.innerHTML).not.toMatch(HUE)
  })

  it('no labels, no warning: the screen does not decide staggered itself', () => {
    render(<SheetPanel system={AGE} values={{ ...AGE_VALUES }} onEdit={vi.fn()} />)
    expect(screen.queryByText(/STAGGERED/)).toBeNull()
  })
})
