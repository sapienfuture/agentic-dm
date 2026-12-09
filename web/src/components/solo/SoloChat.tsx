'use client'

import { useState } from 'react'

import { SourceMark } from '@/components/product/SourceMark'
import { CHROME, SOURCE, SOURCE_EDGE, SOURCE_GLYPH, SOURCE_WORD } from '@/lib/palette'
import { latestByChange, rootOf, voiceOf, type Ruling, type SoloEvent, type Voice } from '@/lib/solo'
import { ChangeLine, RollLine } from './EventViews'
import { PushToTalk } from './PushToTalk'

/** Small chrome buttons on a change (Accept, Reject). */
const ACTION = `${CHROME.row} rounded-md px-2 text-meta`

/** A ruling the GM recorded with `make_ruling`: the §6 invented block. Solo is the
 *  DM's screen, so this draws the mark itself; `SourceMark` is the players' allow-list. */
function RulingBlock({ ruling }: { ruling: Ruling }) {
  return (
    <div data-source="invented" className={`${SOURCE_EDGE.invented} flex flex-col gap-1 pl-4`}>
      <p className="flex items-baseline gap-2">
        <span className={`text-label ${SOURCE.invented}`}>
          {SOURCE_GLYPH.invented}&nbsp;&nbsp;{SOURCE_WORD.invented}
        </span>
        {ruling.reason && <span className="text-meta text-ink-faint">{ruling.reason}</span>}
      </p>
      <p className="text-body">{ruling.ruling}</p>
      <p className="text-meta text-ink-faint">invented: nothing stands behind this.</p>
    </div>
  )
}

/** The GM's reply in the DM's voice (§6): story plain, a verified quote as the book. */
function Reply({ parts }: { parts: Voice[] }) {
  return (
    <>
      {parts.map((p, i) => p.kind === 'story' ? (
        <p key={i} className="whitespace-pre-wrap text-body">{p.text}</p>
      ) : (
        <div key={i} data-source="book" className={`${SOURCE_EDGE.book} flex flex-col gap-1 pl-4`}>
          <p className="flex items-baseline gap-2">
            <SourceMark source="book" />
            <span className="text-meta text-ink-faint">{p.cite}</span>
          </p>
          <p className="font-serif text-canon">{p.slice}</p>
        </div>
      ))}
    </>
  )
}

/** The conversation: your words, the GM's whole reply, and what happened in between. */
export function SoloChat({
  events,
  labels,
  busy,
  campaign,
  onSend,
  onAccept,
  onReject,
}: {
  events: SoloEvent[]
  /** Field name to the label the declaration gives it. */
  labels: Record<string, string>
  busy: boolean
  /** Names the table; with it the input row can offer push-to-talk. */
  campaign?: string
  onSend: (text: string) => void
  onAccept: (id: string) => void
  onReject: (id: string) => void
}) {
  const [text, setText] = useState('')
  const latest = latestByChange(events)
  const send = () => {
    const words = text.trim()
    if (!words || busy) return
    setText('')
    onSend(words)
  }
  return (
    <div className="flex h-full flex-col">
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-3">
        {events.map((e) => {
          if (e.kind === 'turn') {
            return (
              <div key={e.id} className="flex flex-col gap-1">
                <p className="text-ui text-ink-dim">{e.player}</p>
                {e.reply === null
                  ? <p className="text-body text-ink-faint">…</p>
                  : <Reply parts={voiceOf(e.reply, e.quotes)} />}
                {(e.rulings ?? []).map((r, i) => <RulingBlock key={i} ruling={r} />)}
                {e.checks.map((f, i) => (
                  <p key={i} className="text-meta">⚠ {f.detail}</p>
                ))}
              </div>
            )
          }
          if (e.kind === 'roll') return <RollLine key={e.id} roll={e} />
          if (e.kind !== 'sheet_change' || e.change) return null
          const now = latest.get(rootOf(e)) ?? e
          return (
            <div key={e.id} className="flex items-center gap-2">
              <ChangeLine change={e} labels={labels} status={now.status} />
              {now.status === 'proposed' && (
                <>
                  <button type="button" onClick={() => onAccept(e.id)}
                    className={ACTION}>Accept</button>
                  <button type="button" onClick={() => onReject(e.id)}
                    className={ACTION}>Reject</button>
                </>
              )}
            </div>
          )
        })}
        {busy && <p className="text-meta text-ink-faint">The GM is thinking…</p>}
      </div>
      <div className="flex gap-2 border-t border-line p-2">
        <textarea aria-label="Your move" rows={2} value={text}
          onChange={(e) => setText(e.target.value)}
          className="min-w-0 flex-1 rounded-md border border-line bg-ground px-2 py-1 text-body" />
        {campaign && (
          <PushToTalk campaign={campaign} disabled={busy}
            onText={(words) => setText((old) => (old.trim() ? `${old.trimEnd()} ${words}` : words))} />
        )}
        {/* The screen's one primary action (§3): gold, once. */}
        <button type="button" disabled={busy || !text.trim()} onClick={send}
          className={`${CHROME.primary} min-h-11 rounded-md px-4 text-ui`}>Send</button>
      </div>
    </div>
  )
}
