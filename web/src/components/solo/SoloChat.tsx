'use client'

import { useState } from 'react'

import { latestByChange, rootOf, type SoloEvent } from '@/lib/solo'
import { ChangeLine, RollLine } from './EventViews'

/** The conversation: your words, the GM's whole reply, and what happened in between. */
export function SoloChat({
  events,
  labels,
  busy,
  onSend,
  onAccept,
  onReject,
}: {
  events: SoloEvent[]
  /** Field name to the label the declaration gives it. */
  labels: Record<string, string>
  busy: boolean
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
                <p className="whitespace-pre-wrap text-ui">{e.reply ?? '…'}</p>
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
                    className="rounded border border-line px-2 text-meta">Accept</button>
                  <button type="button" onClick={() => onReject(e.id)}
                    className="rounded border border-line px-2 text-meta">Reject</button>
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
          className="min-w-0 flex-1 rounded border border-line bg-ground px-2 py-1 text-ui" />
        <button type="button" disabled={busy || !text.trim()} onClick={send}
          className="rounded border border-line px-3 text-ui">Send</button>
      </div>
    </div>
  )
}
