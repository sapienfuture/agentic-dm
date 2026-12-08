'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { describeFailure, tableAPI, type Found, type Grant } from '@/lib/api'
import { SOURCE, SOURCE_GLYPH } from '@/lib/palette'

/**
 * Everything the table knows, with the switch beside it: a list of what they
 * know (it fits a page), not what they don't. Per-entity `Reveal` stays on the
 * profile and section. Taking something back is not undo; said once.
 */
export default function ToldPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [grants, setGrants] = useState<Grant[]>([])
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Found[]>([])
  const [failed, setFailed] = useState('')

  const load = useCallback(() => {
    tableAPI
      .revealed(campaign)
      .then((r) => setGrants(r.revealed))
      .catch((error) => setFailed(describeFailure(error)))
  }, [campaign])

  useEffect(load, [load])

  useEffect(() => {
    if (!q.trim()) return
    let cancelled = false
    tableAPI
      .search(campaign, q)
      .then((r) => !cancelled && setFound(r.found))
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [q, campaign])

  const told = new Set(grants.map((g) => g.id))
  const shown = q.trim() ? found.filter((f) => !told.has(f.entity_id)) : []

  const act = (call: Promise<unknown>) =>
    call.then(load).catch((error) => setFailed(describeFailure(error)))

  return (
    <Shell campaign={campaign} section="told">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="text-title font-medium text-ink">What your table knows</h1>
        <p className="mt-1 text-ui text-ink-dim">
          Everything else is hidden from them until you say otherwise.
        </p>

        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="tell them about someone…"
          className={`mt-6 w-full rounded-md bg-surface px-2 py-1 text-ui text-ink`}
        />

        {shown.length > 0 && (
          <ul className="mt-2 flex max-h-56 flex-col overflow-y-auto rounded-md border border-line bg-surface/50">
            {shown.map((one) => (
              <li key={one.entity_id}>
                <button
                  onClick={() => act(tableAPI.tellTable(campaign, one.entity_id))}
                  className="flex w-full items-baseline gap-2 px-2 py-1 text-left text-ui hover:bg-overlay"
                >
                  <span className="text-ink">{one.name}</span>
                  {one.plane === 'campaign' && (
                    <span className={`text-label ${SOURCE.yours}`}>
                      {SOURCE_GLYPH.yours}
                    </span>
                  )}
                  <span className="ml-auto label text-ink-faint">
                    tell them
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}

        {/* No hairline per row; rhythm separates them. */}
        <ul className="mt-8 flex flex-col">
          {grants.map((grant) => (
            <li
              key={grant.id}
              className="flex h-11 items-center gap-3 rounded-md pl-3 pr-2 chrome-row"
            >
              <Link
                href={
                  grant.labels.includes('Section')
                    ? `/c/${campaign}/s/${encodeURIComponent(grant.id)}`
                    : `/c/${campaign}/e/${encodeURIComponent(grant.id)}`
                }
                className="truncate text-ui text-ink hover:underline"
              >
                {grant.name}
              </Link>
              {grant.as_name && (
                <span className="shrink-0 text-label text-ink-dim">
                  they call them &ldquo;{grant.as_name}&rdquo;
                </span>
              )}
              {grant.at_session && (
                <span className="shrink-0 text-label text-ink-faint">
                  {/* A bare number would read as a count, so say "session". */}
                  session {grant.at_session.split('-').pop()}
                </span>
              )}
              <button
                onClick={() => act(tableAPI.conceal(campaign, grant.id))}
                className="ml-auto shrink-0 text-label text-ink-dim hover:text-ink"
              >
                take it back
              </button>
            </li>
          ))}
        </ul>

        {grants.length === 0 && !failed && (
          <p className="mt-4 text-ui text-ink-faint">
            You have told them nothing yet.
          </p>
        )}

        <p className="mt-8 text-meta leading-relaxed text-ink-faint">
          Taking something back hides it from here on. It does not unsay it
          &mdash; which is why nothing is shown to your table until you show it.
        </p>

        {failed && <p className="mt-2 text-label text-ink-dim">⚠ {failed}</p>}
      </div>
    </Shell>
  )
}
