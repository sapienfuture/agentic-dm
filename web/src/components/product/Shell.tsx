'use client'

import Link from 'next/link'
import { useEffect, useState, type ReactNode } from 'react'

import { AskOverlay } from '@/components/product/AskOverlay'
import { Door } from '@/components/Door'
import { auth, tableAPI } from '@/lib/api'
import { CHROME } from '@/lib/palette'

/**
 * The frame every product screen sits in (the lab keeps its own at `/lab`).
 *
 * One nav that never moves, naming the campaign. It asks for the role itself
 * so no screen can forget and show a player the DM's nav; a player sees only
 * their six rooms (Tonight, Character, Party, Cast, Journal, Maps), never
 * locked doors. The token loads here because every product screen passes
 * through, so a gated page reads as locked, never empty. The ask box (spec
 * §5) is mounted once here, for both chairs.
 */
export function Shell({
  campaign,
  section,
  children,
  aside,
}: {
  campaign?: string
  section?:
    | 'prep'
    | 'library'
    | 'play'
    | 'solo'
    | 'party'
    | 'settings'
    | 'log'
    | 'told'
    | 'tonight'
    | 'character'
    | 'cast'
    | 'maps'
  children: ReactNode
  aside?: ReactNode
}) {
  const [role, setRole] = useState<string | null>(null)
  const [locked, setLocked] = useState(false)

  useEffect(() => {
    auth.onRefused(() => setLocked(true))
    auth.load()
  }, [])

  useEffect(() => {
    if (!campaign || locked) return
    tableAPI
      .whoami(campaign)
      // An unidentified reader runs the table (no `ACCESS_TOKENS` = one person
      // at their own machine), as the backend rules. A failed call closes every
      // door: neither chair's rooms, since showing the player's would tell the
      // DM their chair had changed when only the backend is away.
      .then((who) => setRole(who.identified ? who.role || 'player' : 'dm'))
      .catch(() => setRole('unknown'))
  }, [campaign, locked])

  const runs = role === 'dm'

  // A refusal is a door, not a blank page: ask for a token before drawing
  // the frame. Opening it reloads, since loaders don't retry failed fetches.
  if (locked) {
    return <Door onOpened={() => window.location.reload()} />
  }

  return (
    <div className="flex h-full flex-col bg-ground text-ink">
      <header className="flex h-11 shrink-0 items-center gap-1 border-b border-line bg-surface px-4 lit">
        <Link
          href="/"
          className="mr-3 shrink-0 text-ui font-medium text-ink hover:text-chrome"
        >
          Table
        </Link>

        {campaign && role !== null && (
          <>
            <span className="mr-3 shrink-0 truncate font-display text-ui font-semibold text-ink-dim">{campaign}</span>
            {/* The tabs scroll, the page does not: neither tab list fits a phone,
                and wrapping or shorter labels both cost more than a swipe.
                `min-w-0` lets the nav shrink; `overflow-x-auto` keeps it local. */}
            <nav className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
              {role === 'unknown' ? null : runs ? (
                <>
                  <Tab href={`/c/${campaign}`} on={section === 'prep'}>
                    Prep
                  </Tab>
                  <Tab href={`/c/${campaign}/log`} on={section === 'log'}>
                    Log
                  </Tab>
                  <Tab href={`/c/${campaign}/party`} on={section === 'party'}>
                    Party
                  </Tab>
                  <Tab href={`/c/${campaign}/library`} on={section === 'library'}>
                    Library
                  </Tab>
                  <Tab href={`/c/${campaign}/play`} on={section === 'play'}>
                    Play
                  </Tab>
                  <Tab href={`/c/${campaign}/solo`} on={section === 'solo'}>
                    Solo
                  </Tab>
                  <Tab href={`/c/${campaign}/told`} on={section === 'told'}>
                    Told
                  </Tab>
                  <Tab href={`/c/${campaign}/settings`} on={section === 'settings'}>
                    Setup
                  </Tab>
                </>
              ) : (
                <>
                  <Tab href={`/c/${campaign}`} on={section === 'tonight'}>
                    Tonight
                  </Tab>
                  <Tab href={`/c/${campaign}/character`} on={section === 'character'}>
                    Character
                  </Tab>
                  <Tab href={`/c/${campaign}/party`} on={section === 'party'}>
                    Party
                  </Tab>
                  <Tab href={`/c/${campaign}/cast`} on={section === 'cast'}>
                    Cast
                  </Tab>
                  <Tab href={`/c/${campaign}/log`} on={section === 'log'}>
                    Journal
                  </Tab>
                  <Tab href={`/c/${campaign}/maps`} on={section === 'maps'}>
                    Maps
                  </Tab>
                </>
              )}
            </nav>
          </>
        )}

        <div className="ml-auto flex shrink-0 items-center gap-3">
          {aside}
          {/* The lab stays reachable: it is how a DM audits an answer. */}
          {/* DM only: its chat reads the whole book and refuses players. */}
          {runs && (
            <Link
              href="/lab"
              className="text-meta text-ink-faint hover:text-ink-dim"
              title="The research instrument: retrieval, subgraph, cost"
            >
              Lab
            </Link>
          )}
        </div>
      </header>

      <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>

      {/* Mounted once so `⌘K`/`Ctrl+K` opens the ask box over any room, for
          both chairs. */}
      {campaign && <AskOverlay campaign={campaign} />}
    </div>
  )
}

function Tab({ href, on, children }: { href: string; on: boolean; children: ReactNode }) {
  return (
    <Link
      href={href}
      // Contrast, never hue (`palette.ts` reserves hues for sources). Selected
      // lifts further and gains weight, legible with colour removed.
      className={`rounded-md px-2 py-1 text-ui ${CHROME.row} ${
        on ? CHROME.selected : 'text-ink-dim'
      }`}
    >
      {children}
    </Link>
  )
}
