'use client'

import Link from 'next/link'

import type { EntityRead } from '@/lib/api'
import { Portraits } from '@/components/product/Portraits'
import { Reveal } from '@/components/product/Reveal'
import { useRuns } from '@/lib/role'
import {
  SOURCE,
  SOURCE_EDGE,
  SOURCE_GLYPH,
  SOURCE_WORD,
} from '@/lib/palette'

/**
 * An entity, as a DM reads it: provenance first, then the book's own sentences,
 * never a model-composed biography (invented prose on the screen whose job is
 * telling the two apart). One layout for every kind; the graph has one shape.
 */
export function EntityProfile({
  entity,
  campaign,
  compact = false,
  onOpenSection,
}: {
  entity: EntityRead
  campaign: string
  /** The popout: what answers "who is this again?" in five seconds, with no
   *  curation controls. */
  compact?: boolean
  onOpenSection?: (sectionId: string) => void
}) {
  // The provenance line is addressed to the DM; a player would read "Yours" wrongly.
  const runs = useRuns(campaign)
  const yours = entity.plane === 'campaign'
  // `◇ INVENTED` is the DM's mark, and `named_by_book` does reach players, so
  // the gate is here: `runs === true` (not `!== false`) fails closed while the
  // role is unknown. A player on a canon figure gets the BOOK branch.
  const unnamed = !yours && !entity.named_by_book && runs === true
  const quotes = entity.named_in.filter((n) => n.says.length > 0)
  const shown = compact ? quotes.slice(0, 3) : quotes
  const connections = compact ? entity.connections.slice(0, 5) : entity.connections

  return (
    <article className={compact ? '' : 'mx-auto max-w-3xl px-6 py-12'}>
      <header className="flex gap-4">
        <Portraits
          entityId={entity.entity_id}
          campaign={campaign}
          labels={entity.labels}
          compact={compact}
        />

        <div className="min-w-0 flex-1">
          <h1
            className={`font-medium text-ink ${
              compact ? 'text-title' : 'text-title'
            }`}
          >
            {entity.name}
          </h1>

          {/* The glyph is mandatory: a hue alone fails a reader without colour. */}
          <p className="mt-1 flex flex-wrap items-baseline gap-x-2 label">
            {yours ? (
              <>
                <span className={SOURCE.yours}>
                  {SOURCE_GLYPH.yours} {runs === false ? 'YOUR DM WROTE THIS' : SOURCE_WORD.yours}
                </span>
                <span className="text-ink-faint">
                  {runs === false ? 'not in the book' : 'written for this campaign'}
                </span>
              </>
            ) : unnamed ? (
              <>
                <span className={SOURCE.invented}>
                  {SOURCE_GLYPH.invented} {SOURCE_WORD.invented}
                </span>
                <span className="text-ink-faint">not named in the book</span>
              </>
            ) : (
              <>
                <span className={SOURCE.book}>
                  {SOURCE_GLYPH.book} {SOURCE_WORD.book}
                </span>
                <span className="text-ink-faint">
                  named in {quotes.length} section{quotes.length === 1 ? '' : 's'}
                </span>
              </>
            )}
          </p>

          <p className="mt-2 text-meta text-ink-faint">
            {entity.labels.join(' · ').toLowerCase() || 'unclassified'}
          </p>

          {entity.role && (
            <p className="mt-2 text-ui text-ink-dim">{entity.role}</p>
          )}

          {/* What the table knows; never on the popout (not a five-second question). */}
          {!compact && (
            <div className="mt-3">
              <Reveal
                campaign={campaign}
                target={entity.entity_id}
                name={entity.name}
              />
            </div>
          )}
        </div>
      </header>

      {/* The invented block in its own grammar: dashed edge, glyph and word, ink body. */}
      {unnamed && !compact && (
        <div className={`mt-4 pl-4 ${SOURCE_EDGE.invented}`}>
          <p className={`label ${SOURCE.invented}`}>
            {SOURCE_GLYPH.invented} {SOURCE_WORD.invented}
          </p>
          <p className="mt-1 text-body text-ink-dim">
            No section of the book says this name. It came from the extraction,
            so what it connects to may well be right &mdash; but do not quote it
            as the book&rsquo;s wording at the table.
          </p>
        </div>
      )}

      {/* What is established, quoted exactly; the API sorts canon first. */}
      {shown.length > 0 && (
        <section className="mt-6">
          <h2 className="label text-ink-faint">
            Established
          </h2>
          <ul className="mt-2 flex flex-col gap-3">
            {shown.map((where) => (
              <li key={where.section_id}>
                <button
                  onClick={() => onOpenSection?.(where.section_id)}
                  disabled={!onOpenSection}
                  className="block w-full text-left disabled:cursor-default"
                >
                  <span className="label">
                    <span
                      className={
                        where.plane === 'campaign' ? SOURCE.yours : SOURCE.book
                      }
                    >
                      {where.plane === 'campaign'
                        ? SOURCE_GLYPH.yours
                        : SOURCE_GLYPH.book}
                    </span>{' '}
                    <span className="text-ink-faint">
                      {where.heading || where.section_id}
                    </span>
                  </span>
                  {/* The book's sentence, in the book's face. */}
                  <p
                    className={`mt-1 ${
                      where.plane === 'campaign'
                        ? 'text-body text-ink-dim'
                        : 'font-serif text-canon text-ink'
                    }`}
                  >
                    {where.says[0]}
                  </p>
                </button>
              </li>
            ))}
          </ul>
          {compact && quotes.length > shown.length && (
            <p className="mt-2 text-meta text-ink-faint">
              and {quotes.length - shown.length} more
            </p>
          )}
        </section>
      )}

      {/* The DM's own note; the server never sends it to a player (second lock). */}
      {entity.invented.length > 0 && !compact && runs === true && (
        <section className="mt-6">
          <h2 className="label text-ink-faint">
            Invented for this campaign
          </h2>
          <ul className={`mt-2 flex flex-col gap-1 pl-4 ${SOURCE_EDGE.invented}`}>
            {entity.invented.map((line, i) => (
              <li key={i} className="text-body text-ink">
                <span className={`mr-1.5 text-label ${SOURCE.invented}`}>
                  {SOURCE_GLYPH.invented}
                </span>
                {line}
              </li>
            ))}
          </ul>
          {/* What it means, said in words, not trusted to colour. */}
          <p className="mt-2 text-meta text-ink-faint">
            invented &mdash; nothing stands behind this.
          </p>
        </section>
      )}

      {connections.length > 0 && (
        <section className="mt-6">
          <h2 className="label text-ink-faint">
            Connections
          </h2>
          <ul className="mt-2 flex flex-col gap-1">
            {connections.map((c, i) => (
              <li key={i} className="flex items-baseline gap-2 text-ui">
                {/* A guess says so; the extractor is often wrong. */}
                <span
                  className={
                    c.status === 'accepted' ? 'text-ink-dim' : 'text-ink-faint'
                  }
                >
                  {c.dir === 'out' ? '→' : '←'}
                </span>
                <span className="text-meta uppercase tracking-wide text-ink-faint">
                  {c.rel.toLowerCase().replace(/_/g, ' ')}
                </span>
                <Link
                  href={`/c/${campaign}/e/${encodeURIComponent(c.other_id)}`}
                  className="text-ink hover:underline"
                >
                  {c.other}
                </Link>
                {/* The glyph travels with the hue. */}
                {c.other_plane === 'campaign' && (
                  <span className={`text-label ${SOURCE.yours}`}>
                    {SOURCE_GLYPH.yours}
                  </span>
                )}
                {c.status !== 'accepted' && (
                  <span className="text-label text-ink-faint">guessed</span>
                )}
              </li>
            ))}
          </ul>
          {compact && entity.connections.length > connections.length && (
            <p className="mt-2 text-meta text-ink-faint">
              and {entity.connections.length - connections.length} more
            </p>
          )}
        </section>
      )}

      {compact && (
        <Link
          href={`/c/${campaign}/e/${encodeURIComponent(entity.entity_id)}`}
          className="mt-6 inline-block text-meta text-ink-dim underline hover:text-ink"
        >
          Open profile
        </Link>
      )}
    </article>
  )
}
