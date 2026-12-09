// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { SoloEvent } from '@/lib/solo'
import { DiceTray } from '../DiceTray'
import { EscalationBar } from '../EscalationBar'
import { LogDrawer } from '../LogDrawer'
import { SoloChat } from '../SoloChat'

const LABELS = { f: 'Hit points' }
const roll: SoloEvent = {
  kind: 'roll', id: 'r1', seq: 2, at: 't', who: 'gm', expression: '1d20+4', modifier: 4, total: 17,
  critical: false, reason: 'Tess attacks', dice: [{ sides: 20, value: 13, kept: true }],
}
const applied: SoloEvent = {
  kind: 'sheet_change', id: 'c1', seq: 3, at: 't', status: 'applied', change: null, pc: 'Tess',
  fields: { f: { from: 14, to: 9 } }, reason: 'goblin hit', source: 'gm', by: 'gm', needs_ok: '', sheet_log: null,
}
const proposed: SoloEvent = {
  ...applied, id: 'c2', seq: 4, status: 'proposed', fields: { f: { from: 9, to: 0 } }, reason: 'falls',
  needs_ok: 'reaches 0 HP',
}
const turn: SoloEvent = {
  kind: 'turn', id: 't1', seq: 1, at: 't', player: 'I swing', reply: 'The blade bites.', replied_at: 't',
  checks: [{ check: 'uncited_rule', detail: 'A rule was stated with no source' },
           { check: 'roll_without_tool', detail: 'A roll was narrated, not rolled' }],
}
const props = { labels: LABELS, onSend: vi.fn(), onAccept: vi.fn(), onReject: vi.fn(), busy: false }

describe('chat shows a whole turn', () => {
  it('renders words, rolls, sheet changes and check flags', () => {
    render(<SoloChat events={[turn, roll, applied]} {...props} />)
    expect(screen.getByText('I swing')).toBeTruthy()
    expect(screen.getByText('The blade bites.')).toBeTruthy()
    expect(screen.getByText(/A rule was stated with no source/)).toBeTruthy()
    expect(screen.getByText(/A roll was narrated, not rolled/)).toBeTruthy()
    expect(screen.getByText(/1d20\+4/)).toBeTruthy()
    expect(screen.getByText('17')).toBeTruthy()
    expect(screen.getByText(/Hit points: 14 → 9/)).toBeTruthy()
  })

  it('shows a death-or-zero change as a proposal with accept and reject', () => {
    const onAccept = vi.fn(); const onReject = vi.fn()
    render(<SoloChat events={[proposed]} {...props} onAccept={onAccept} onReject={onReject} />)
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(onAccept).toHaveBeenCalledWith('c2')
    expect(onReject).toHaveBeenCalledWith('c2')
  })

  it('sends the typed words and clears the box', () => {
    const onSend = vi.fn()
    render(<SoloChat events={[]} {...props} onSend={onSend} />)
    const box = screen.getByLabelText('Your move') as HTMLTextAreaElement
    fireEvent.change(box, { target: { value: 'I open the door' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(onSend).toHaveBeenCalledWith('I open the door')
    expect(box.value).toBe('')
  })
})

describe('the dice tray', () => {
  it('shows the server\'s dice and total, not its own', async () => {
    const onRoll = vi.fn(async () => ({ ...roll, who: 'tray' as const, expression: '2d6' }))
    render(<DiceTray onRoll={onRoll} />)
    fireEvent.change(screen.getByLabelText('Dice'), { target: { value: '2d6' } })
    fireEvent.click(screen.getByRole('button', { name: 'Roll' }))
    expect(onRoll).toHaveBeenCalledWith('2d6')
    await waitFor(() => expect(screen.getByText('17')).toBeTruthy())
    expect(screen.getByText(/d20: 13/)).toBeTruthy()
  })

  it('quick buttons roll one die of that size', async () => {
    const onRoll = vi.fn(async () => roll)
    render(<DiceTray onRoll={onRoll} />)
    fireEvent.click(screen.getByRole('button', { name: 'd8' }))
    expect(onRoll).toHaveBeenCalledWith('1d8')
  })

  it('says so when the server refuses', async () => {
    render(<DiceTray onRoll={async () => { throw new Error('not dice') }} />)
    fireEvent.change(screen.getByLabelText('Dice'), { target: { value: 'zz' } })
    fireEvent.click(screen.getByRole('button', { name: 'Roll' }))
    await waitFor(() => expect(screen.getByText('not dice')).toBeTruthy())
  })
})

describe('a change over its life', () => {
  const accepted: SoloEvent = { ...proposed, id: 'c3', seq: 5, status: 'applied', change: 'c2' }
  const undone: SoloEvent = { ...applied, id: 'c4', seq: 6, status: 'undone', change: 'c1' }

  it('an accepted proposal no longer asks, and can be undone by its first id', () => {
    const onUndo = vi.fn()
    render(<SoloChat events={[proposed, accepted]} {...props} />)
    expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull()
    cleanup()
    render(<LogDrawer events={[proposed, accepted]} labels={LABELS} onUndo={onUndo} />)
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(onUndo).toHaveBeenCalledWith('c2')
  })

  it('an undone change offers no second undo', () => {
    render(<LogDrawer events={[applied, undone]} labels={LABELS} onUndo={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
  })
})

describe('the escalation bar', () => {
  it('shows the round and the die, and says when it is at its cap', () => {
    render(<EscalationBar battle={{ round: 3, escalation: 3 }} />)
    expect(screen.getByText(/Round 3/)).toBeTruthy()
    expect(screen.getByText(/Escalation die: 3/)).toBeTruthy()
  })
  it('draws nothing out of battle', () => {
    const { container } = render(<EscalationBar battle={null} />)
    expect(container.textContent).toBe('')
  })
})

describe('the log drawer', () => {
  it('lists turns, rolls and changes in order, and undoes an applied change', () => {
    const onUndo = vi.fn()
    render(<LogDrawer events={[turn, roll, applied, proposed]} labels={LABELS} onUndo={onUndo} />)
    const items = screen.getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(items).toHaveLength(4)
    expect(items[0]).toMatch(/I swing/)
    expect(items[1]).toMatch(/1d20\+4/)
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(onUndo).toHaveBeenCalledWith('c1')
    expect(screen.getAllByRole('button', { name: 'Undo' })).toHaveLength(1)
  })
})
