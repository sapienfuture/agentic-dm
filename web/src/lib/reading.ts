/**
 * A section's body, split into what a reader sees: prose, read-aloud passages,
 * and the book's own illustrations in place. Alongside the lab's plain-text
 * `forReading`, not instead of it.
 */

export type ReadingBlock =
  | { kind: 'prose'; text: string }
  | { kind: 'aloud'; text: string }
  | { kind: 'illustration'; src: string; alt: string }

/**
 * The book's Markdown italics, turned back into emphasis. Only emphasis, and
 * only around whole words: this is not a Markdown renderer and must not become
 * one; the fewer transformations of the book's prose, the better.
 */
const EMPHASIS = /(^|[\s(\["'])_([^_\n]+)_(?=[\s).,;:!?\]"']|$)/g

export function withEmphasis(text: string): string {
  return text.replace(EMPHASIS, (_all, before, inner) => `${before}\u2063${inner}\u2063`)
}

/** The invisible separator `withEmphasis` puts around an emphasised run, so it
 *  cannot collide with anything the book prints. */
export const EMPHASIS_MARK = '\u2063' 

/** An image on a line of its own -- the book's own figure placement. */
const FIGURE = /^!\[([^\]]*)\]\(([^)\s]+)\)\s*$/

/** Boxed read-aloud text, transcribed as Markdown blockquotes; gets `text-aloud`. */
const QUOTED = /^>\s?/

export function readingBlocks(text: string, heading: string): ReadingBlock[] {
  const lines = text.split('\n')

  // Drop a first heading that repeats the drawer's; later headings are structure.
  const first = lines.findIndex((line) => line.trim() !== '')
  if (first >= 0 && lines[first].replace(/^#+\s*/, '').trim() === heading.trim()) {
    lines.splice(0, first + 1)
  }

  const blocks: ReadingBlock[] = []
  let run: string[] = []
  let aloud: string[] = []

  const flush = () => {
    const prose = run.join('\n').trim()
    if (prose) blocks.push({ kind: 'prose', text: prose })
    run = []
  }

  // A run of quoted lines is one passage; splitting per line breaks sentences.
  const flushAloud = () => {
    const said = aloud.join('\n').trim()
    if (said) blocks.push({ kind: 'aloud', text: said })
    aloud = []
  }

  for (const line of lines) {
    if (QUOTED.test(line)) {
      flush()
      aloud.push(line.replace(QUOTED, ''))
      continue
    }
    // A blank line inside a quote keeps the passage open; anything else ends it.
    if (aloud.length && line.trim() === '') {
      aloud.push('')
      continue
    }
    flushAloud()

    const figure = FIGURE.exec(line)
    if (figure) {
      flush()
      blocks.push({
        kind: 'illustration',
        src: figure[2],
        // The harvester's alt is often the literal "image"; the caption is the
        // next prose line, so drop it rather than repeat it.
        alt: figure[1] && figure[1].toLowerCase() !== 'image' ? figure[1] : '',
      })
      continue
    }
    run.push(line)
  }
  flush()
  flushAloud()
  return blocks
}
