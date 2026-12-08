// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { SheetPanel } from '../SheetPanel'
import { AGE, AGE_VALUES, FIVE } from './fixtures'

describe('the sheet is drawn from the declaration', () => {
  it('shows a 13th Age style declaration: groups, labels, every kind of editor', () => {
    render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={vi.fn()} />)
    for (const label of ['Core', 'Recovery', 'Story', 'Powers']) {
      expect(screen.getByRole('heading', { name: label })).toBeTruthy()
    }
    expect((screen.getByLabelText('Hit points') as HTMLInputElement).value).toBe('14')
    expect((screen.getByLabelText('One Unique Thing') as HTMLInputElement).value).toBe('Raised by owls')
    expect((screen.getByLabelText('Stance') as HTMLSelectElement).value).toBe('wary')
    expect(screen.getByText('sly')).toBeTruthy()
    expect((screen.getByLabelText('Background 1') as HTMLInputElement).value).toBe('Sailor')
    expect(screen.getByRole('checkbox', { name: 'Used this battle 1' })).toBeTruthy()
  })

  it('draws a 5e style declaration with the same code', () => {
    render(<SheetPanel system={FIVE} values={{ health: 9, inspiration: 1 }} onEdit={vi.fn()} />)
    expect((screen.getByLabelText('Health') as HTMLInputElement).value).toBe('9')
    expect((screen.getByRole('checkbox', { name: 'Inspiration' }) as HTMLInputElement).checked).toBe(true)
  })

  it('sends only the changed field on a manual edit', () => {
    const onEdit = vi.fn()
    render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={onEdit} />)
    const hp = screen.getByLabelText('Hit points')
    fireEvent.change(hp, { target: { value: '9' } })
    fireEvent.blur(hp)
    expect(onEdit).toHaveBeenCalledWith({ hp: 9 })
  })

  it('ticks a usage box inside a record list as one whole list', () => {
    const onEdit = vi.fn()
    render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={onEdit} />)
    fireEvent.click(screen.getByRole('checkbox', { name: 'Used this battle 1' }))
    expect(onEdit).toHaveBeenCalledWith({ moves: [{ title: 'Flame lash', spent: 1 }] })
  })

  it('offers conditions only on the list whose vocabulary is conditions', () => {
    const { container } = render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={vi.fn()} />)
    const listOf = (label: string) => screen.getByLabelText(label).getAttribute('list')
    expect(listOf('Add to Tags')).toBeNull()
    const id = listOf('Add to Status')
    expect(id).toBeTruthy()
    const options = Array.from(container.querySelectorAll(`datalist[id="${id}"] option`))
      .map((o) => o.getAttribute('value'))
    expect(options).toEqual(['Dazed', 'Weakened'])
  })

  it('adds a word to a list', () => {
    const onEdit = vi.fn()
    render(<SheetPanel system={AGE} values={AGE_VALUES} onEdit={onEdit} />)
    const box = screen.getByLabelText('Add to Tags')
    fireEvent.change(box, { target: { value: 'brave' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    expect(onEdit).toHaveBeenCalledWith({ tags: ['sly', 'brave'] })
  })
})
