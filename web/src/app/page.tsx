'use client'

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useCallback, useEffect, useState } from 'react'

import { Door } from '@/components/Door'
import { Shell } from '@/components/product/Shell'
import { auth, describeFailure, labAPI, tableAPI, type SystemOption, type BookRow, type CampaignInfo } from '@/lib/api'

/**
 * The way in: pick a table. The campaign is the container, and it lives in the
 * URL so everything is addressable. "Table" names the product, not a campaign
 * (`sky` in `palette.ts` already means "the table", a provenance hue).
 */
export default function Home() {
  const router = useRouter()
  const [locked, setLocked] = useState<boolean | null>(null)
  const [campaigns, setCampaigns] = useState<CampaignInfo[]>([])
  const [reachable, setReachable] = useState(true)
  const [systems, setSystems] = useState<SystemOption[]>([])
  const [books, setBooks] = useState<BookRow[]>([])
  const [making, setMaking] = useState(false)
  const [name, setName] = useState('')
  const [system, setSystem] = useState('')
  const [book, setBook] = useState('')
  const [failed, setFailed] = useState('')

  // A callback, not an await in the effect body: setState in a promise callback
  // keeps a cascading render out of first paint.
  const open = useCallback(() => {
    labAPI
      .campaigns()
      .then((found) => {
        setFailed('')
        setCampaigns(found.campaigns)
        tableAPI.books().then((r) => {
          setBooks(r.books)
          setSystems(r.systems)
        }).catch(() => setFailed('Could not load game systems. Reload to try again.'))
        setReachable(true)
        setLocked(false)
      })
      .catch((error) => {
        // A 401 raises the Door via `auth.onRefused`; anything else is
        // unreachable and must never read as "you have no tables".
        if (String(error).includes('401')) return
        setReachable(false)
        setLocked(false)
      })
  }, [])

  useEffect(() => {
    auth.onRefused(() => setLocked(true))
    auth.load()
    open()
  }, [open])

  // A slug is derived, not asked for: it keys every node and can never change.
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')

  const make = () => {
    if (!slug || !system) return
    setFailed('')
    tableAPI
      .createTable(slug, name.trim(), book, system)
      .then((made) => router.push(`/c/${made.slug}`))
      .catch((error) => setFailed(describeFailure(error)))
  }

  if (locked === null) return <div className="h-full bg-ground" />
  if (locked) return <Door onOpened={open} />

  return (
    <Shell>
      <div className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="screen-title text-ink">Your tables</h1>
        <p className="mt-2 max-w-prose text-ui leading-relaxed text-ink-dim">
          Each one draws on the books it was set up with. What the book says and
          what you wrote are kept apart everywhere in here.
        </p>

        {/* Caution is not a source: reliability is a glyph and muted text, not a hue. */}
        {!reachable && (
          <p className="mt-8 text-ui text-ink-dim">
            ⚠ Could not reach the API. This is not &ldquo;you have no
            tables&rdquo; &mdash; it may be starting up.
          </p>
        )}

        <div className="mt-8 flex flex-col gap-2">
          {campaigns.map((c) => (
            <Link
              key={c.slug}
              href={`/c/${c.slug}`}
              className="group flex h-14 items-center gap-3 rounded-md bg-surface px-4 lit transition-colors hover:bg-overlay"
            >
              <span className="font-medium text-ink group-hover:text-ink">
                {c.name}
              </span>
              <span className="text-meta text-ink-faint">{c.slug}</span>
              <span className="ml-auto text-meta tabular-nums text-ink-faint">
                {c.sections} sections
              </span>
            </Link>
          ))}

          {reachable && campaigns.length === 0 && !making && (
            <p className="text-ui text-ink-dim">No tables yet.</p>
          )}
        </div>

        {/* Making a table here, not only from the command line. */}
        <div className="mt-6">
          {making ? (
            <div className="flex flex-col gap-2 rounded-md bg-surface p-4 lit">
              <input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="what do you call it?"
                className="rounded-md bg-overlay px-2 py-1 text-ui text-ink focus:border-line"
              />
              <label className="flex flex-col gap-1 text-ui text-ink-dim">
                Game system
                <select
                  value={system}
                  onChange={(e) => setSystem(e.target.value)}
                  className="rounded-md bg-overlay px-2 py-1 text-ui text-ink"
                >
                  <option value="" disabled>Choose a system</option>
                  {systems.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
                </select>
              </label>
              <select
                value={book}
                onChange={(e) => setBook(e.target.value)}
                className="rounded-md bg-overlay px-2 py-1 text-ui text-ink-dim"
              >
                <option value="">no book yet</option>
                {books.map((b) => (
                  <option key={b.slug} value={b.slug}>
                    {b.title}
                  </option>
                ))}
              </select>
              <div className="flex items-baseline gap-3">
                <button
                  onClick={make}
                  disabled={!slug || !system}
                  className="rounded-md bg-chrome px-3 py-1 text-meta text-ground transition-colors hover:bg-ink disabled:opacity-30"
                >
                  make it
                </button>
                <button
                  onClick={() => setMaking(false)}
                  className="text-label text-ink-faint hover:text-ink-dim"
                >
                  cancel
                </button>
                {slug && <span className="text-label text-ink-faint">{slug}</span>}
              </div>
              {failed && <p className="text-label text-ink-dim">⚠ {failed}</p>}
            </div>
          ) : (
            <button
              onClick={() => setMaking(true)}
              className="text-ui text-ink-dim hover:text-ink"
            >
              Start a table
            </button>
          )}
        </div>
      </div>
    </Shell>
  )
}
