'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { describeFailure, tableAPI, type MapRow } from '@/lib/api'

/**
 * Everywhere the table has been shown.
 *
 * `MAPS_PLAYER` already scopes the list by seat, so no second filter here.
 * "No maps yet." waits for `ready` (set on success and refusal), so an empty
 * room is never claimed before the fetch answers.
 */
export default function MapsPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [maps, setMaps] = useState<MapRow[]>([])
  const [ready, setReady] = useState(false)
  const [failed, setFailed] = useState('')

  const load = useCallback(() => {
    tableAPI
      .maps(campaign)
      .then((r) => {
        setMaps(r.maps)
        setReady(true)
      })
      .catch((error) => {
        setFailed(describeFailure(error))
        setReady(true)
      })
  }, [campaign])

  useEffect(load, [load])

  return (
    <Shell campaign={campaign} section="maps">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="text-title font-medium text-ink">Maps</h1>

        {failed && <p className="mt-3 text-meta text-ink-dim">⚠ {failed}</p>}

        {ready && maps.length === 0 && !failed && (
          <p className="mt-6 text-ui text-ink-faint">No maps yet.</p>
        )}

        <ul className="mt-6 flex flex-col gap-1">
          {maps.map((m) => (
            <li key={m.id}>
              {/* Encoded like every other id link, so an odd id can't break the href. */}
              <Link
                href={`/c/${campaign}/m/${encodeURIComponent(m.id)}`}
                className="flex items-baseline gap-3 rounded-md px-2 py-2 text-ui text-ink hover:underline"
              >
                {m.name}
                <span className="text-label text-ink-faint">{m.place}</span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </Shell>
  )
}
