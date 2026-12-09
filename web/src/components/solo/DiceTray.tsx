'use client'

import { useState } from 'react'

import { describeFailure, } from '@/lib/api'
import { CHROME } from '@/lib/palette'
import type { RollEvent } from '@/lib/solo'
import { RollLine } from './EventViews'

//: Quick buttons; the system declaration can drive these later.
const QUICK = [20, 6, 8, 10, 12, 4]

//: Chrome rows, 44px tall below `md` so a thumb finds them (§8 Solo).
const DIE = `${CHROME.row} min-h-11 rounded-md px-3 text-ui md:min-h-8`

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
          className="min-h-11 w-28 rounded-md border border-line bg-ground px-2 font-mono text-ui md:min-h-8" />
        <button type="button" disabled={!text.trim()} onClick={() => roll(text.trim())}
          className={`${DIE} font-medium disabled:opacity-40`}>Roll</button>
        {QUICK.map((n) => (
          <button key={n} type="button" onClick={() => roll(`1d${n}`)}
            className={`${DIE} font-mono`}>d{n}</button>
        ))}
      </div>
      {error && <p role="alert" className="text-meta">{error}</p>}
      {last && <RollLine roll={last} />}
    </div>
  )
}
