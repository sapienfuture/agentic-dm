'use client'

import { useState } from 'react'

import { describeFailure, } from '@/lib/api'
import type { RollEvent } from '@/lib/solo'
import { RollLine } from './EventViews'

//: Quick buttons; the system declaration can drive these later.
const QUICK = [20, 6, 8, 10, 12, 4]

/** Free dice notation plus quick buttons. Every number comes from the server. */
export function DiceTray({ onRoll }: { onRoll: (expression: string) => Promise<RollEvent> }) {
  const [text, setText] = useState('')
  const [last, setLast] = useState<RollEvent | null>(null)
  const [error, setError] = useState('')

  const roll = async (expression: string) => {
    setError('')
    try {
      setLast(await onRoll(expression))
    } catch (e) {
      setError(describeFailure(e))
    }
  }

  return (
    <div className="flex flex-col gap-2 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <input aria-label="Dice" placeholder="2d6+3" value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && text.trim()) roll(text.trim()) }}
          className="w-28 rounded border border-line bg-ground px-1.5 py-0.5 text-ui" />
        <button type="button" disabled={!text.trim()} onClick={() => roll(text.trim())}
          className="rounded border border-line px-2 py-0.5 text-ui">Roll</button>
        {QUICK.map((n) => (
          <button key={n} type="button" onClick={() => roll(`1d${n}`)}
            className="rounded border border-line px-2 py-0.5 text-meta">d{n}</button>
        ))}
      </div>
      {error && <p role="alert" className="text-meta">{error}</p>}
      {last && <RollLine roll={last} />}
    </div>
  )
}
