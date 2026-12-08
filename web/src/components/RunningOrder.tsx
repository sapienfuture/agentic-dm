'use client'

import { useCallback, useEffect, useState } from 'react'
import type { OrderRow } from '@/lib/api'
import { labAPI } from '@/lib/api'
import { Card } from './ui'

//: Every campaign's "we are here", in one key.
const PINS = 'agent-lab:playing'

/**
 * What this table plays, in order: the book with your cuts and insertions.
 * Skipped sections stay in place, struck through, so they can be put back.
 * The order is derived from the chain on each ask, never cached here.
 */
export function RunningOrder({
  campaign,
  refreshKey,
  onRead,
}: {
  campaign: string | null
  refreshKey: number
  onRead: (sectionId: string) => void
}) {
  const [rows, setRows] = useState<OrderRow[]>([])
  //: A filter for mid-session (the DM knows the name); grouping for browsing.
  const [filter, setFilter] = useState('')
  const [openChapters, setOpenChapters] = useState<Set<string>>(new Set())
  //: Where the table is: kept in the browser, not the graph, since it is a fact
  //  about a session in progress. One lazy read of every campaign's pin, which
  //  neither cascades renders nor breaks hydration.
  //: What is being dragged and where it would land: onto a row puts it inside,
  //  between rows puts it after. A tree must offer both axes.
  const [dragging, setDragging] = useState<string | null>(null)
  const [over, setOver] = useState<{ id: string; where: 'inside' | 'after' } | null>(null)

  const drop = async (target: OrderRow, where: 'inside' | 'after') => {
    if (!campaign || !dragging || dragging === target.section_id) return
    setDragging(null)
    setOver(null)
    try {
      if (where === 'inside') await labAPI.nest(campaign, dragging, target.section_id)
      else await labAPI.move(campaign, dragging, target.section_id)
      await load()
    } catch (error) {
      // The ontology's refusal, shown as written.
      setFailed(error instanceof Error ? error.message : String(error))
    }
  }

  const [pins, setPins] = useState<Record<string, string>>(() => {
    if (typeof window === 'undefined') return {}
    try {
      return JSON.parse(window.localStorage.getItem(PINS) || '{}')
    } catch {
      return {}
    }
  })
  const playing = campaign ? (pins[campaign] ?? null) : null

  const markPlaying = (sectionId: string) => {
    if (!campaign) return
    const next = { ...pins }
    if (playing === sectionId) delete next[campaign]
    else next[campaign] = sectionId
    window.localStorage.setItem(PINS, JSON.stringify(next))
    setPins(next)
  }
  const [failed, setFailed] = useState('')
  const [busy, setBusy] = useState('')

  const load = useCallback(async () => {
    if (!campaign) return
    try {
      setRows((await labAPI.runningOrder(campaign)).sections)
      setFailed('')
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    }
  }, [campaign])

  useEffect(() => {
    if (!campaign) return
    // Guarded rather than cleared synchronously: a table switch mid-fetch
    // would otherwise paint the previous table's order under the new name.
    let cancelled = false
    labAPI
      .runningOrder(campaign)
      .then((r) => {
        if (!cancelled) setRows(r.sections)
      })
      .catch((error) => {
        if (!cancelled) setFailed(error instanceof Error ? error.message : String(error))
      })
    return () => {
      cancelled = true
    }
  }, [campaign, refreshKey])

  const toggle = async (row: OrderRow) => {
    if (!campaign || busy) return
    setBusy(row.section_id)
    try {
      if (row.skipped) await labAPI.unskip(campaign, row.section_id)
      else await labAPI.skip(campaign, row.section_id)
      await load()
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy('')
    }
  }

  if (!campaign) {
    return (
      <Card title="Running order">
        <p className="p-3 text-meta leading-relaxed text-ink-dim">
          Pick a table to see what it plays. A canon-only session has no running
          order — it is just the book.
        </p>
      </Card>
    )
  }

  const mine = rows.filter((r) => r.origin === 'campaign').length
  const cut = rows.filter((r) => r.skipped).length
  const needle = filter.trim().toLowerCase()
  const shown = needle
    ? rows.filter((r) => r.heading.toLowerCase().includes(needle))
    : rows
  const groups = byChapter(shown)
  // How deep each row sits, walked from its parent chain, so an encounter
  // during a scene draws inside it rather than as a sibling.
  const depthOf = new Map<string, number>()
  const byId = new Map(rows.map((r) => [r.section_id, r]))
  const walk = (row: OrderRow): number => {
    const cached = depthOf.get(row.section_id)
    if (cached !== undefined) return cached
    depthOf.set(row.section_id, 0) // breaks a cycle rather than hanging on one
    const parent = row.parent ? byId.get(row.parent) : undefined
    const deep = parent ? walk(parent) + 1 : 0
    depthOf.set(row.section_id, deep)
    return deep
  }
  rows.forEach(walk)
  // A chapter holding the DM's own material opens by default.
  const isOpen = (chapter: string) =>
    openChapters.has(chapter) ||
    (openChapters.size === 0 &&
      groups.find((g) => g.chapter === chapter)?.mine !== 0)

  return (
    <Card title="Running order">
      <div className="flex items-baseline gap-2 border-b border-line px-3 py-2">
        <input
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="find a scene…"
          className="min-w-0 flex-1 rounded-md border border-line bg-surface/60 px-2 py-1 text-meta focus:border-line"
        />
        <span className="shrink-0 text-meta tabular-nums text-ink-faint">
          {shown.length === rows.length
            ? `${rows.length - cut} · ${mine} yours`
            : `${shown.length} found`}
        </span>
      </div>
      {failed && <p className="px-3 py-2 text-meta text-ink-dim">{failed}</p>}
      <ol className="max-h-[26rem] overflow-y-auto p-1">
        {groups.map((group) => (
          <li key={group.chapter}>
            {/* Chapters collapse, except while filtering: a hidden result is a failed search. */}
            {!filter && (
              <button
                onClick={() =>
                  setOpenChapters((prior) => {
                    const next = new Set(prior)
                    if (next.has(group.chapter)) next.delete(group.chapter)
                    else next.add(group.chapter)
                    return next
                  })
                }
                className="flex w-full items-baseline gap-1 rounded-md px-2 py-1 text-left label text-ink-dim hover:bg-overlay/40"
              >
                <span className="text-ink-faint">
                  {isOpen(group.chapter) ? '▾' : '▸'}
                </span>
                <span className="min-w-0 flex-1 truncate">
                  {prettyChapter(group.chapter)}
                </span>
                <span className="tabular-nums text-ink-faint">
                  {group.rows.length}
                  {group.mine > 0 && (
                    <span className="text-yours/70"> ·{group.mine}</span>
                  )}
                </span>
              </button>
            )}
            {(filter !== '' || isOpen(group.chapter)) && (
              <ol>
                {group.rows.map((row) => (
                  <li
                    key={row.section_id}
                    // Only your own sections drag; the book's are drop targets only.
                    draggable={row.origin === 'campaign'}
                    onDragStart={() => setDragging(row.section_id)}
                    onDragEnd={() => { setDragging(null); setOver(null) }}
                    onDragOver={(event) => {
                      if (!dragging || dragging === row.section_id) return
                      event.preventDefault()
                      const box = event.currentTarget.getBoundingClientRect()
                      // The lower quarter is the seam BETWEEN rows; anywhere
                      // else means into the row itself.
                      const where =
                        event.clientY > box.bottom - box.height / 4 ? 'after' : 'inside'
                      setOver({ id: row.section_id, where })
                    }}
                    onDragLeave={() => setOver((o) => (o?.id === row.section_id ? null : o))}
                    onDrop={(event) => {
                      event.preventDefault()
                      drop(row, over?.where ?? 'inside')
                    }}
                    className={`group flex items-baseline gap-2 rounded-md px-2 py-1 hover:bg-overlay/40 ${
                      row.section_id === playing ? 'bg-overlay' : ''
                    } ${dragging === row.section_id ? 'opacity-40' : ''} ${
                      over?.id === row.section_id && over.where === 'inside'
                        ? 'bg-overlay/60'
                        : ''
                    } ${
                      over?.id === row.section_id && over.where === 'after'
                        ? 'border-b border-ink-dim'
                        : ''
                    }`}
                  >
                    <button
                      onClick={() => markPlaying(row.section_id)}
                      title={row.section_id === playing ? 'not here any more' : 'we are here'}
                      className={`w-2 shrink-0 text-label ${
                        row.section_id === playing
                          ? 'text-ink'
                          : 'text-transparent group-hover:text-ink-faint'
                      }`}
                    >
                      ▶
                    </button>
            {/* The heading is the door to reading the section. */}
            <button
              onClick={() => onRead(row.section_id)}
              style={{ paddingLeft: `${(depthOf.get(row.section_id) ?? 1) - 1}rem` }}
              className={`min-w-0 flex-1 truncate text-left text-meta hover:underline ${
                row.skipped
                  ? 'text-ink-faint line-through'
                  : row.origin === 'campaign'
                    ? 'text-yours'
                    : 'text-ink-dim'
              }`}
              title={row.section_id}
            >
              {row.heading}
            </button>
            {row.origin === 'campaign' && (
              <span className="shrink-0 label text-yours/80">
                yours
              </span>
            )}
            {row.origin === 'canon' && (
              <button
                onClick={() => toggle(row)}
                disabled={busy === row.section_id}
                className="shrink-0 text-label text-ink-faint opacity-0 transition-opacity group-hover:opacity-100 hover:text-ink-dim"
              >
                {row.skipped ? 'restore' : 'cut'}
              </button>
            )}
                  </li>
                ))}
              </ol>
            )}
          </li>
        ))}
      </ol>
    </Card>
  )
}

/** `prisoner-13` reads as `Prisoner 13` to somebody scanning for a scene. */
function prettyChapter(slug: string) {
  return slug
    .split('-')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

/**
 * The order as chapters, in the order the chain visits them. Not sorted: a
 * running order is a sequence the DM arranged.
 */
function byChapter(rows: OrderRow[]) {
  const groups: { chapter: string; rows: OrderRow[]; mine: number }[] = []
  const index = new Map<string, number>()
  // A campaign row inherits the chapter it was inserted into, so a DM scene sits
  // where they put it rather than in a "Yours" bucket at the end.
  let carried = 'elsewhere'
  for (const row of rows) {
    const chapter = row.chapter || carried
    carried = chapter
    if (!index.has(chapter)) {
      index.set(chapter, groups.length)
      groups.push({ chapter, rows: [], mine: 0 })
    }
    const group = groups[index.get(chapter)!]
    group.rows.push(row)
    if (row.origin === 'campaign') group.mine += 1
  }
  return groups
}
