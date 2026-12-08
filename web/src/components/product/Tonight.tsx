'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'

import { tableAPI, type CharacterRow, type Held, type LogNight, type MapRow, type SessionRow, type Whoami } from '@/lib/api'
import { CHROME } from '@/lib/palette'
import { Sittings } from '@/components/product/Sittings'
import { SourceMark } from '@/components/product/SourceMark'

/**
 * The room you open on a Thursday: the world as the table knows it now, not a
 * chronicle (sessions are a trail across the top and the Journal).
 *
 * Your character leads the rail; before one exists the tile reads "Make your
 * character". Every tile is a door: nothing wears `CHROME.row`'s hover without
 * going somewhere. Five independent loads, so one slow read never blanks the rest.
 *
 * Sittings are `Sittings` rendered here, never listed twice. No sitting is picked
 * as "next": `s.on` is unparsed free text. Only `nights[0]` claims an order
 * (`player.log` sorts by number). The ask box lives in `Shell` behind Cmd/Ctrl-K.
 */
export function Tonight({ campaign, who }: { campaign: string; who: Whoami | null }) {
  const [sessions, setSessions] = useState<SessionRow[]>([])
  const [nights, setNights] = useState<LogNight[]>([])
  const [held, setHeld] = useState<Held[]>([])
  const [maps, setMaps] = useState<MapRow[]>([])
  const [chars, setChars] = useState<CharacterRow[]>([])

  const loadSessions = useCallback(() => {
    tableAPI
      .sessions(campaign)
      .then((r) => setSessions(r.sessions))
      .catch(() => undefined)
  }, [campaign])

  const loadLog = useCallback(() => {
    tableAPI
      .log(campaign)
      .then((r) => setNights(r.log))
      .catch(() => undefined)
  }, [campaign])

  const loadInventory = useCallback(() => {
    tableAPI
      .inventory(campaign)
      .then((r) => setHeld(r.held))
      .catch(() => undefined)
  }, [campaign])

  const loadMaps = useCallback(() => {
    tableAPI
      .maps(campaign)
      .then((r) => setMaps(r.maps))
      .catch(() => undefined)
  }, [campaign])

  const loadCharacters = useCallback(() => {
    tableAPI
      .characters(campaign)
      .then((r) => setChars(r.characters))
      .catch(() => undefined)
  }, [campaign])

  useEffect(loadSessions, [loadSessions])
  useEffect(loadLog, [loadLog])
  useEffect(loadInventory, [loadInventory])
  useEffect(loadMaps, [loadMaps])
  useEffect(loadCharacters, [loadCharacters])

  // `nights[0]` is the last night played.
  const last = nights[0]

  // `mine`/`active` are the server's answers; roster names are display-shaped.
  const me = chars.filter((c) => c.mine).find((c) => c.active)
    ?? chars.filter((c) => c.mine)[0]

  return (
    <div className="mx-auto grid max-w-5xl gap-8 px-6 py-12 md:grid-cols-[1fr_18rem]">
      <div>
        <h1 className="text-title font-medium text-ink">Tonight</h1>

        {/* `Sittings` brings its own heading, bar and answer buttons. */}
        <div className="mt-4">
          <Sittings campaign={campaign} who={who} />
        </div>

        <section className="mt-8">
          <h2 className="label text-ink-faint">Last time</h2>
          {last ? (
            <div className="mt-1">
              <p className="text-ui text-ink">
                {last.title || `Session ${last.number}`}
              </p>
              {last.learned.length > 0 && (
                <ul className="mt-2 flex flex-col gap-1">
                  {last.learned.map((one) => (
                    <li key={one.id}>
                      {/* A scene to the scene, anybody else to their profile. */}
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
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <p className="mt-1 text-ui text-ink-faint">Nothing played yet.</p>
          )}
        </section>

        {/* The trail: one line per session, each opening that night in the Journal. */}
        <section className="mt-8">
          <h2 className="label text-ink-faint">The trail so far</h2>
          <ol className="mt-2 flex flex-col">
            {sessions.map((session) => (
              <li key={session.id}>
                <Link
                  href={`/c/${campaign}/log#session-${session.number}`}
                  className={`flex h-9 items-center gap-3 rounded-md px-2 ${CHROME.row}`}
                >
                  <span className="text-ui text-ink">
                    {session.title || `Session ${session.number}`}
                  </span>
                  <span className="ml-auto shrink-0 text-meta text-ink-faint">
                    #{session.number}
                  </span>
                </Link>
              </li>
            ))}
            {sessions.length === 0 && (
              <li className="py-2 text-ui text-ink-faint">No sessions logged yet.</li>
            )}
          </ol>
        </section>
      </div>

      <aside>
        <h2 className="label text-ink-faint">Your character</h2>
        <div className="mt-3">
          {me ? (
            <Link
              href={`/c/${campaign}/character`}
              className={`flex h-9 items-center gap-3 rounded-md px-2 ${CHROME.row}`}
            >
              <span className="text-ui text-ink">{me.name}</span>
              <span className="ml-auto shrink-0 text-label text-ink-faint">
                {me.vitals.hp_current} / {me.vitals.hp_max} HP
              </span>
            </Link>
          ) : (
            <Link
              href={`/c/${campaign}/character`}
              className="text-ui text-ink-faint hover:text-ink-dim"
            >
              Make your character
            </Link>
          )}
        </div>

        <h2 className="mt-8 label text-ink-faint">What the party carries</h2>
        <ul className="mt-3 flex flex-col gap-1">
          {held.map((one) => (
            <li key={one.item_id} className="flex items-baseline gap-2">
              <span className="text-ui text-ink">{one.name}</span>
              {/* As in `party/page.tsx`: only a campaign-plane item earns a mark. */}
              {one.plane === 'campaign' && <SourceMark source="yours" />}
              {one.holder && (
                <span className="ml-auto shrink-0 text-label text-ink-faint">
                  {one.holder}
                </span>
              )}
            </li>
          ))}
          {held.length === 0 && (
            <li className="text-ui text-ink-faint">Nobody is carrying anything.</li>
          )}
        </ul>

        <h2 className="mt-8 label text-ink-faint">Where we are</h2>
        <ul className="mt-3 flex flex-col gap-1">
          {maps.map((map) => (
            <li key={map.id}>
              {/* No map index exists, so each map is its own door. */}
              <Link
                href={`/c/${campaign}/m/${encodeURIComponent(map.id)}`}
                className="text-ui text-ink hover:underline"
              >
                {map.name}
              </Link>
            </li>
          ))}
          {maps.length === 0 && (
            <li className="text-ui text-ink-faint">No maps seen yet.</li>
          )}
        </ul>
      </aside>
    </div>
  )
}
