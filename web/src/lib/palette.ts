/**
 * Colour is a trust carrier in this product, so it may not also be decoration.
 * A hue names a source, and nothing else may borrow it:
 *
 *   book      the published book
 *   yours     written for this campaign
 *   table     said in conversation, in no book
 *   invented  the model supplied it, nothing stands behind it
 *
 * Chrome is lightness plus one hue of its own, gold, used for nothing else
 * (`CHROME`, `DESIGN.md` §3); caution is a ⚠, not a hue. Hues are searched for
 * colour-blind separation, and hue never works alone: every source also has a
 * glyph, and the book is set in a serif. Values live in `globals.css` as tokens.
 */

/** The four sources. Nothing else may use these. */
export const SOURCE = {
  book: 'text-book',
  yours: 'text-yours',
  table: 'text-table',
  invented: 'text-invented',
} as const

/** The left edge that marks a row or block; dashed for invented, so the
 *  broken line says it without colour. */
export const SOURCE_EDGE = {
  book: 'border-l-2 border-book',
  yours: 'border-l-2 border-yours',
  table: 'border-l-2 border-table',
  invented: 'border-l-2 border-dashed border-invented',
} as const

/** The mandatory non-colour channel. An inline mention in a hue with no glyph
 *  is a bug, not a style choice. */
export const SOURCE_GLYPH = {
  book: '§',
  yours: '✎',
  table: '❝',
  invented: '◇',
} as const

/** The source in words, beside the hue so they cannot drift apart. */
export const SOURCE_WORD = {
  book: 'BOOK',
  yours: 'YOURS',
  table: 'TABLE',
  invented: 'INVENTED',
} as const

export type Source = keyof typeof SOURCE

/** Chrome: lightness, and gold where it must be found.
 *
 *  Interactivity is a step on the ground ladder: hover lifts, selection lifts
 *  more, adds weight and a gold underline; focus rings in gold; one gold-filled
 *  primary action per screen, its label in the ground colour.
 */
export const CHROME = {
  /** A row or tab that responds to the pointer. */
  row: 'chrome-row transition-colors',
  /** The chosen row, tab or option. Fill, weight and the gold underline. */
  selected: 'chrome-selected',
  /** The one action a screen is for. Once per screen. */
  primary:
    'bg-chrome text-ground font-medium hover:bg-ink transition-colors disabled:opacity-40',
  /** A panel that catches the light from above, instead of a shadow. */
  lit: 'bg-surface lit',
  /** A draggable divider under the cursor. */
  grip: 'bg-line hover:bg-ink-faint transition-colors',
} as const

/** Reliability, on its own axis. The glyph carries it, not the colour. */
export const CAUTION = 'text-ink-dim'
