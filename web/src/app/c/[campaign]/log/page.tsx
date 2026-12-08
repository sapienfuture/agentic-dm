'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { SourceMark } from '@/components/product/SourceMark'
import { describeFailure, tableAPI, type LogNight } from '@/lib/api'
import { CHROME } from '@/lib/palette'

/**
 * The adventure so far, by the night it happened.
 *
 * Derived, never stored (a stored log would disagree with the graph), in the
 * table's words, nothing generated: it is the record. The latest night is
 * expanded; earlier ones are compact cards that keep their `#session-{n}`
 * anchor for `Tonight`'s links. Learned rows carry `<SourceMark>` when they
 * have a plane; `read`/`met` is what the party did, not where it came from.
 */
export default function LogPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [nights, setNights] = useState<LogNight[]>([])
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState('')

  useEffect(() => {
    tableAPI
      .log(campaign)
      .then((r) => {
        setNights(r.log)
        setReady(true)
      })
      // Set, not swallowed: a dropped request must not read as "Your DM has not
      // shown the table anything."
      .catch((error) => {
        setReady(true)
        setFailed(describeFailure(error))
      })
  }, [campaign])

  // `nights[0]` is the last night played: `LOG` orders `DESC`.
  const [latest, ...earlier] = nights

  return (
    <Shell campaign={campaign} section="log">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="text-title font-medium text-ink">The adventure so far</h1>
        <p className="mt-1 text-ui text-ink-dim">
          What your table has been told, and the night you were told it.
        </p>

        {latest && (
          <div className="mt-8" id={`session-${latest.number}`}>
            <NightHeading night={latest} />

            <ul className="mt-3 flex flex-col border-l border-line pl-4">
              {latest.learned.map((one) => (
                <li key={one.id} className="flex h-11 items-center gap-2">
                  <Link
                    href={
                      one.kind === 'scene'
                        ? `/c/${campaign}/s/${encodeURIComponent(one.id)}`
                        : `/c/${campaign}/e/${encodeURIComponent(one.id)}`
                    }
                    className="text-ui text-ink-dim hover:underline"
                  >
                    {one.name}
                  </Link>
                  {/* Read and met are not sources; they get no source hue. */}
                  <span className="label text-ink-faint">
                    {one.kind === 'scene' ? 'read' : 'met'}
                  </span>
                  {/* No plane, no mark. */}
                  {one.plane && (
                    <SourceMark source={one.plane === 'campaign' ? 'yours' : 'book'} />
                  )}
                </li>
              ))}
              {latest.learned.length === 0 && (
                <li className="py-2 text-ui text-ink-faint">
                  Nothing was shown to the table this session.
                </li>
              )}
            </ul>
          </div>
        )}

        {/* Earlier nights as compact cards, each keeping its anchor. */}
        {earlier.length > 0 && (
          <ol className="mt-8 flex flex-col gap-3">
            {earlier.map((night) => (
              <li
                key={night.number}
                id={`session-${night.number}`}
                className="rounded-md border border-line p-3"
              >
                <NightHeading night={night} compact />

                {night.learned.length > 0 && (
                  <ul className="mt-2 flex flex-wrap gap-x-1 gap-y-1">
                    {night.learned.map((one) => (
                      <li key={one.id}>
                        <Link
                          href={
                            one.kind === 'scene'
                              ? `/c/${campaign}/s/${encodeURIComponent(one.id)}`
                              : `/c/${campaign}/e/${encodeURIComponent(one.id)}`
                          }
                          className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-meta text-ink-dim ${CHROME.row}`}
                        >
                          {one.name}
                          <span className="text-label text-ink-faint">
                            {one.kind === 'scene' ? 'read' : 'met'}
                          </span>
                          {/* No plane, no mark. */}
                          {one.plane && (
                            <SourceMark source={one.plane === 'campaign' ? 'yours' : 'book'} />
                          )}
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ol>
        )}

        {failed && (
          <p className="mt-8 text-meta text-ink-dim">⚠ {failed}</p>
        )}

        {ready && !failed && nights.length === 0 && (
          <p className="mt-8 text-ui text-ink-faint">
            Nothing yet. Your DM has not shown the table anything.
          </p>
        )}

        {/* Assurance copy is not a source claim, so no book hue. */}
        <p className="mt-10 text-meta text-ink-faint">
          Everything here is quoted from the book or written by your DM. None of
          it was made up by a machine.
        </p>
      </div>
    </Shell>
  )
}

/** The title/date row, shared by the expanded night and its compact cards --
 *  one place naming a night, so the two shapes never say it differently. */
function NightHeading({ night, compact }: { night: LogNight; compact?: boolean }) {
  return (
    <div className="flex items-baseline gap-3">
      <h2 className={compact ? 'text-ui text-ink' : 'text-ui font-medium text-ink'}>
        {night.number === 0 ? 'Before the first session' : `Session ${night.number}`}
      </h2>
      {night.title && <span className="text-ui text-ink-dim">{night.title}</span>}
      {night.held_on && (
        <span className="ml-auto text-label tabular-nums text-ink-faint">
          {night.held_on.slice(0, 10)}
        </span>
      )}
    </div>
  )
}
