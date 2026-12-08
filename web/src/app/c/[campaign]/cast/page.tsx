'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { SourceMark } from '@/components/product/SourceMark'
import { tableAPI, type CastMember } from '@/lib/api'

/**
 * Everyone the table has met, under the names the table learned.
 *
 * `name` is already the alias (`cast_for` resolves `as_name` server-side; the
 * true name is not in the payload). Never rebuild a display name from other fields.
 *
 * The mark reads `plane`, not `as_name` (a property of the reveal): 'campaign'
 * is YOURS, any other non-empty plane is BOOK, and '' gets no mark, as in
 * `Tonight.tsx`. The grid is `auto-fill`/`minmax`, so nothing counts to four.
 */
export default function CastPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [cast, setCast] = useState<CastMember[]>([])

  const load = useCallback(() => {
    tableAPI
      .cast(campaign)
      .then((r) => setCast(r.cast))
      .catch(() => undefined)
  }, [campaign])

  useEffect(load, [load])

  return (
    <Shell campaign={campaign} section="cast">
      <div className="mx-auto max-w-5xl px-6 py-12">
        <h1 className="text-title font-medium text-ink">Cast</h1>
        <p className="mt-1 text-ui text-ink-dim">Everyone your table has met.</p>

        <div
          className="mt-8 grid gap-4"
          style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(14rem, 1fr))' }}
        >
          {cast.map((member) => (
            <Link
              key={member.id}
              href={`/c/${campaign}/e/${encodeURIComponent(member.id)}`}
              className="flex flex-col gap-2 rounded-md border border-line bg-surface/40 p-3 chrome-row"
            >
              <div className="flex items-center gap-3">
                <Face name={member.name} portrait={member.portrait} />
                <div className="min-w-0">
                  <p className="truncate text-ui text-ink">{member.name}</p>
                  {member.kind && (
                    <p className="text-label uppercase text-ink-faint">{member.kind}</p>
                  )}
                </div>
              </div>

              {member.blurb && (
                <p className="text-ui text-ink-dim">{member.blurb}</p>
              )}

              <div className="mt-auto flex items-center gap-3 pt-1">
                {member.plane && (
                  <SourceMark source={member.plane === 'campaign' ? 'yours' : 'book'} />
                )}
                {member.at_session && (
                  <span className="text-label text-ink-faint">
                    met session {member.at_session.split('-').pop()}
                  </span>
                )}
              </div>
            </Link>
          ))}
        </div>

        {cast.length === 0 && (
          <p className="mt-8 text-ui text-ink-faint">Nobody has been revealed to the table yet.</p>
        )}
      </div>
    </Shell>
  )
}

/** The portrait, or initials when there is none. Never fetches for the empty
 *  case: `tableAPI.cast` already joined the portrait id. */
function Face({ name, portrait }: { name: string; portrait: string }) {
  if (portrait) {
    return (
      // A plain <img>: content-addressed bytes from our own API, already immutable.
      /* eslint-disable-next-line @next/next/no-img-element */
      <img
        src={tableAPI.assetURL(portrait)}
        alt=""
        className="h-11 w-11 shrink-0 rounded-full object-cover"
      />
    )
  }
  return (
    <span
      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-overlay text-ui text-ink-dim"
      aria-hidden
    >
      {initials(name)}
    </span>
  )
}

function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  if (words.length === 0) return '?'
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase()
  return (words[0][0] + words[words.length - 1][0]).toUpperCase()
}
