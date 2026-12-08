/**
 * The colour vocabulary the working set is read in, shared by the ledger and
 * the graph so the two views cannot drift apart.
 *
 * How a node arrived is a second axis, so it is carried by shape and contrast,
 * never the source hues `palette.ts` reserves.
 */

/** How a thing got here, by SHAPE. Weakest evidence gets the emptiest mark. */
export const HOW_GLYPH: Record<string, string> = {
  seeded: '●', // filled: a name the question itself resolved
  named: '◐', // half: the answer happened to say it
  expanded: '○', // hollow: a tool reached for it
}

/** Contrast, not hue. Brighter is stronger evidence. */
export const HOW_COLOUR: Record<string, string> = {
  seeded: '#e5e5e5',
  named: '#a3a3a3',
  expanded: '#737373',
}

export const HOW_LABEL: Record<string, string> = {
  seeded: 'resolved from a question',
  named: 'named in an answer',
  expanded: 'fetched by a tool',
}

/** A name known only inside a relationship line: no id here, and a
 *  follow-up cannot resolve through it. Dimmest of all, and hollow. */
export const NOT_HELD = '#525252'
export const NOT_HELD_GLYPH = '○'
