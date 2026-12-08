// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { SoloEvent } from '@/lib/solo'
import { DiceTray } from '../DiceTray'
import { LogDrawer } from '../LogDrawer'
import { SoloChat } from '../SoloChat'

const roll: SoloEvent = {
  kind: 'roll', seq: 2, at: 't', who: 'gm', expression: '1d20+4', modifier: 4, total: 17,
  reason: 'Tess attacks', dice: [{ sides: 20, value: 13, kept: true }],
}
const applied: SoloEvent = {
  kind: 'sheet_change', seq: 3, at: 't', id: 'c1', status: 'applied', field: 'f', label: 'Hit points',
  from: 14, to: 9, reason: 'goblin hit',
}
const proposed: SoloEvent = { ...applied, seq: 4, id: 'c2', status: 'proposed', to: 0, reason: 'falls' }
const turn: SoloEvent = {
  kind: 'turn', seq: 1, at: 't', player: 'I swing', gm: 'The blade bites.',
  flags: [{ kind: 'uncited_rule', message: 'A rule was stated with no source' },
          { kind: 'roll_without_tool', message: 'A roll was narrated, not rolled' }],
}

describe('chat shows a whole turn', () => {
  it('renders words, rolls, sheet changes and check flags', () => {
    render(<SoloChat events={[turn, roll, applied]} onSend={vi.fn()} onAccept={vi.fn()} onReject={vi.fn()} busy={false} />)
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
    render(<SoloChat events={[proposed]} onSend={vi.fn()} onAccept={onAccept} onReject={onReject} busy={false} />)
    fireEvent.click(screen.getByRole('button', { name: 'Accept' }))
    fireEvent.click(screen.getByRole('button', { name: 'Reject' }))
    expect(onAccept).toHaveBeenCalledWith('c2')
    expect(onReject).toHaveBeenCalledWith('c2')
  })

  it('sends the typed words and clears the box', () => {
    const onSend = vi.fn()
    render(<SoloChat events={[]} onSend={onSend} onAccept={vi.fn()} onReject={vi.fn()} busy={false} />)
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

describe('the log drawer', () => {
  it('lists turns, rolls and changes in order, and undoes an applied change', () => {
    const onUndo = vi.fn()
    render(<LogDrawer events={[turn, roll, applied, proposed]} onUndo={onUndo} />)
    const items = screen.getAllByRole('listitem').map((li) => li.textContent ?? '')
    expect(items).toHaveLength(4)
    expect(items[0]).toMatch(/I swing/)
    expect(items[1]).toMatch(/1d20\+4/)
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
    expect(onUndo).toHaveBeenCalledWith('c1')
    expect(screen.getAllByRole('button', { name: 'Undo' })).toHaveLength(1)
  })
})
