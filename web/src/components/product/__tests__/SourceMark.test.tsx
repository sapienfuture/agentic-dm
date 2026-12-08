// @vitest-environment jsdom
/** The promise, in the smallest component that carries it. */
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { SourceMark } from '@/components/product/SourceMark'
import { SOURCE } from '@/lib/palette'

describe('a source mark', () => {
  it('names its source in words, not only in colour', () => {
    render(<SourceMark source="book" />)
    expect(screen.getByText(/BOOK/)).toBeTruthy()
  })

  it('carries a glyph as well, so colour is never the only channel', () => {
    const { container } = render(<SourceMark source="table" />)
    expect(container.textContent).toContain('❝')
    expect(container.textContent).toContain('TABLE')
  })

  it("carries the hue palette.ts assigns the source, not a hardcoded or swapped one", () => {
    const { container } = render(<SourceMark source="table" />)
    expect(container.querySelector('span')?.className).toContain(SOURCE.table)
  })

  it('gives book and table different hues -- the pair most at risk under deuteranopia', () => {
    const book = render(<SourceMark source="book" />)
    const table = render(<SourceMark source="table" />)
    const bookClass = book.container.querySelector('span')?.className
    const tableClass = table.container.querySelector('span')?.className
    expect(bookClass).toContain(SOURCE.book)
    expect(tableClass).toContain(SOURCE.table)
    expect(bookClass).not.toBe(tableClass)
  })

  it('refuses to render the invented mark, which is the DM\'s alone', () => {
    // `player/reader.py` nulls `invented` for players; if a payload carries it
    // anyway, this component must not show it.
    // @ts-expect-error deliberately outside the union
    const { container } = render(<SourceMark source="invented" />)
    expect(container.textContent).toBe('')
  })
})
