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

const turn = (reply: string, checks: { check: string; detail: string }[] = []): SoloEvent => ({
  kind: 'turn', id: 't1', seq: 1, at: 't', player: 'I jump the gap', reply, replied_at: 't', checks,
})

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
  const QUOTED =
    'You brace and leap. "At the start of each round after the first, the escalation die ' +
    'rises by one." [13a2e-hh:combat/escalation-die] Your boots find the ledge.'

  it('a quoted rule the checks passed is a book block: glyph, word, citation, serif', () => {
    render(<SoloChat events={[turn(QUOTED)]} {...props} />)
    const words = screen.getByText(/the escalation die rises by one/)
    expect(words.className).toMatch(/\bfont-serif\b/)
    const block = words.closest('[data-source="book"]') as HTMLElement
    expect(block).toBeTruthy()
    expect(block.className).toMatch(/\bborder-book\b/)
    expect(block.textContent).toMatch(/§\s+BOOK/)
    expect(block.textContent).toMatch(/13a2e-hh:combat\/escalation-die/)
  })

  it('the story around it stays plain prose, never marked invented', () => {
    const { container } = render(<SoloChat events={[turn(QUOTED)]} {...props} />)
    const story = screen.getByText(/You brace and leap\./)
    expect(story.className).toMatch(/\btext-body\b/)
    expect(story.closest('[data-source]')).toBeNull()
    expect(screen.getByText(/Your boots find the ledge\./).closest('[data-source]')).toBeNull()
    expect(container.textContent).not.toMatch(/INVENTED/)
  })

  it('a quote the checks flagged is not shown as the book', () => {
    const flagged = turn(QUOTED, [{
      check: 'quote',
      detail: "quotes 'At the start…', not the words of 13a2e-hh:combat/escalation-die",
    }])
    const { container } = render(<SoloChat events={[flagged]} {...props} />)
    expect(container.querySelector('[data-source="book"]')).toBeNull()
  })

  it('a citation no lookup returned is not shown as the book either', () => {
    const unknown = turn(QUOTED, [{
      check: 'citation',
      detail: 'cites 13a2e-hh:combat/escalation-die, which no lookup returned this turn',
    }])
    const { container } = render(<SoloChat events={[unknown]} {...props} />)
    expect(container.querySelector('[data-source="book"]')).toBeNull()
  })

  it('a reply with no quoted rule is one plain paragraph', () => {
    const { container } = render(<SoloChat events={[turn('The goblin flees.')]} {...props} />)
    expect(container.querySelector('[data-source]')).toBeNull()
    expect(screen.getByText('The goblin flees.').className).toMatch(/\btext-body\b/)
  })
})
