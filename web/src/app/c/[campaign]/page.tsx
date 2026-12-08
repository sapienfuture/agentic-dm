'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { Sittings } from '@/components/product/Sittings'
import { Tonight } from '@/components/product/Tonight'
import {
  labAPI,
  tableAPI,
  type CampaignElement,
  type OrderRow,
  type Whoami,
} from '@/lib/api'
import { CHROME, SOURCE, SOURCE_EDGE, SOURCE_GLYPH } from '@/lib/palette'

/**
 * The table's own page: what is coming, and who is in it -- for a DM.
 *
 * Prep is the default posture, so the DM's own material leads. A player gets
 * `Tonight` instead (with `Sittings` inside it, for their RSVPs) and none of
 * the DM's fetches, which would only 403. The ask box lives in `Shell`'s
 * `AskOverlay`, mounted once, not here.
 */
export default function CampaignHome() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [order, setOrder] = useState<OrderRow[]>([])
  const [cast, setCast] = useState<CampaignElement[]>([])
  const [who, setWho] = useState<Whoami | null>(null)

  useEffect(() => {
    tableAPI.whoami(campaign).then(setWho).catch(() => undefined)
  }, [campaign])

  // DM-only fetches, so a player's load doesn't earn two 403s.
  useEffect(() => {
    if (!who || (who.identified && who.role !== 'dm')) return
    labAPI.runningOrder(campaign).then((r) => setOrder(r.sections)).catch(() => undefined)
    labAPI.elements(campaign).then((r) => setCast(r.elements)).catch(() => undefined)
  }, [campaign, who])

  const yours = order.filter((row) => row.origin === 'campaign')
  const next = order.filter((row) => !row.skipped).slice(0, 8)
  // Unknown is not the DM: show neither column until `whoami` answers.
  const runs = who !== null && (who.role === 'dm' || !who.identified)
  const plays = who !== null && !runs

  return (
    <Shell campaign={campaign} section={runs ? 'prep' : 'tonight'}>
      {plays && <Tonight campaign={campaign} who={who} />}

      {runs && (
      <div className="mx-auto grid max-w-5xl gap-8 px-6 py-12 md:grid-cols-[1fr_18rem]">
        <div>
          <h1 className="text-title font-medium text-ink">What&rsquo;s next</h1>
          <p className="mt-1 text-ui text-ink-dim">
            The book&rsquo;s order, with your scenes where you put them.
          </p>

          <ol className="mt-6 flex flex-col">
            {next.map((row) => (
              <li key={row.section_id}>
                <Link
                  href={`/c/${campaign}/s/${encodeURIComponent(row.section_id)}`}
                  className={`flex h-9 items-center gap-3 rounded-md px-2 ${CHROME.row} ${
                    row.origin === 'campaign' ? SOURCE_EDGE.yours : ''
                  }`}
                >
                  {/* Row text stays ink; the edge carries the hue, this the glyph. */}
                  <span className="text-ui text-ink">{row.heading}</span>
                  {row.origin === 'campaign' && (
                    <span className={`shrink-0 text-label ${SOURCE.yours}`}>
                      {SOURCE_GLYPH.yours}
                    </span>
                  )}
                  <span className="ml-auto shrink-0 text-meta text-ink-faint">
                    {row.chapter}
                  </span>
                </Link>
              </li>
            ))}
            {order.length === 0 && (
              <li className="py-2 text-ui text-ink-faint">
                Nothing in the running order yet.
              </li>
            )}
          </ol>
        </div>

        <aside>
          {/* Said once, at the top: every name here is the DM's own, so per-row
              hue would distinguish nothing. */}
          <h2 className={`label ${SOURCE.yours}`}>
            {SOURCE_GLYPH.yours} your cast
          </h2>
          <ul className="mt-3 flex flex-col gap-1">
            {cast.slice(0, 14).map((element) => (
              <li key={element.entity_id} className="leading-6">
                <Link
                  href={`/c/${campaign}/e/${encodeURIComponent(element.entity_id)}`}
                  className="text-ui text-ink hover:underline"
                >
                  {element.name}
                </Link>
                {element.role && (
                  <span className="ml-2 text-meta text-ink-faint">
                    {element.role}
                  </span>
                )}
              </li>
            ))}
            {cast.length === 0 && (
              <li className="text-ui text-ink-faint">Nobody yet.</li>
            )}
          </ul>
          <p className="mt-4 text-label text-ink-faint">
            {yours.length} of {order.length} scenes are yours
          </p>

          <div className="mt-8">
            <Sittings campaign={campaign} who={who} />
          </div>
        </aside>
      </div>
      )}
    </Shell>
  )
}
