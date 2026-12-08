'use client'

import { SOURCE, SOURCE_GLYPH, SOURCE_WORD } from '@/lib/palette'

/**
 * Where one claim came from, in hue, glyph and word at once (`DESIGN.md` §6):
 * the glyph and word carry it where colour fails.
 *
 * No `invented` case: `player/reader.py` nulls it for players, and if a payload
 * ever carries it this renders nothing rather than becoming the leak.
 *
 * Guards at call sites: an entity row names all three sources (guard on the
 * field: `cast/page.tsx`, `log/page.tsx`); an item row marks only what the DM
 * wrote (guard on `plane === 'campaign'`: `party/page.tsx`, `Tonight.tsx`).
 * The runtime check is an allow-list, so a new or mistyped source never shows.
 */
export type PlayerSource = 'book' | 'yours' | 'table'

/** The only sources a player may ever see; an allow-list, not
 *  `!== 'invented'`. */
const PLAYER_SOURCES: readonly string[] = ['book', 'yours', 'table']

export function SourceMark({ source }: { source: PlayerSource }) {
  // Fails closed: anything not allowed renders nothing.
  if (!PLAYER_SOURCES.includes(source)) return null
  // The word comes from `palette.ts`, the one provenance contract.
  const word = SOURCE_WORD[source]
  return (
    <span className={`text-label ${SOURCE[source]}`}>
      {SOURCE_GLYPH[source]}&nbsp;&nbsp;{word}
    </span>
  )
}
