import type { GeneratedReply } from '@/lib/api'
import { labAPI } from '@/lib/api'
import type { Source } from '@/lib/palette'

export interface SourceClaim {
  claim: string
  cite: string
}

export interface SourceGroup {
  source: Source
  claims: SourceClaim[]
}

/**
 * The one place the API's names (`from_canon`, `from_context`) meet the
 * palette's (book, table), so labels never drift between screens.
 *
 * Order is the palette's: book, yours, table, invented. An empty source is
 * omitted, not rendered as a blank list that looks like a failed load.
 */
export function splitOf(reply: GeneratedReply): SourceGroup[] {
  const bare = (claims: string[] | undefined): SourceClaim[] =>
    (claims ?? []).map((claim) => ({ claim, cite: '' }))

  const groups: SourceGroup[] = [
    { source: 'book', claims: reply.from_canon ?? [] },
    { source: 'yours', claims: reply.from_yours ?? [] },
    { source: 'table', claims: bare(reply.from_context) },
    { source: 'invented', claims: bare(reply.invented) },
  ]
  return groups.filter((g) => g.claims.length > 0)
}

export type StoreBody = Parameters<typeof labAPI.store>[0]

/**
 * A scene a person typed: every source list is truly empty, and
 * `generated_body: ''` tells it apart from a draft accepted unchanged.
 */
export function handWrittenStore(a: {
  campaign: string
  title: string
  body: string
  anchor: string
}): StoreBody {
  return {
    campaign: a.campaign,
    kind: 'scene',
    title: a.title,
    body: a.body,
    generated_body: '',
    from_canon: [],
    from_yours: [],
    invented: [],
    from_context: [],
    sources: [],
    anchor: a.anchor,
    model: '',
  }
}

/**
 * A draft the DM kept: `body` has their edits, `generated_body` the model's
 * original, so hand-editing does not erase the split.
 */
export function draftedStore(a: {
  campaign: string
  reply: GeneratedReply
  body: string
  anchor: string
}): StoreBody {
  return {
    campaign: a.campaign,
    kind: a.reply.kind,
    title: a.reply.title,
    body: a.body,
    generated_body: a.reply.body,
    from_canon: a.reply.from_canon ?? [],
    from_yours: a.reply.from_yours ?? [],
    invented: a.reply.invented ?? [],
    from_context: a.reply.from_context ?? [],
    sources: a.reply.sources ?? [],
    anchor: a.anchor,
    model: a.reply.model,
  }
}
