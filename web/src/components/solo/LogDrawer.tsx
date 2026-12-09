'use client'

import { CHROME } from '@/lib/palette'
import { latestByChange, rootOf, type SoloEvent } from '@/lib/solo'
import { ChangeLine, RollLine } from './EventViews'

/** Everything that happened, in order. An applied change can be taken back here. */
export function LogDrawer({
  events,
  labels,
  onUndo,
}: {
  events: SoloEvent[]
  labels: Record<string, string>
  onUndo: (id: string) => void
}) {
  const latest = latestByChange(events)
  return (
    <ol className="flex flex-col gap-1 p-3">
      {events.map((e) => (
        <li key={e.id} className="flex items-center gap-2 text-ui">
          {e.kind === 'turn' && <span>Turn · {e.player}</span>}
          {e.kind === 'roll' && <RollLine roll={e} />}
          {e.kind === 'sheet_change' && (
            <>
              <ChangeLine change={e} labels={labels} />
              {e.status === 'applied' && latest.get(rootOf(e)) === e && (
                <button type="button" onClick={() => onUndo(rootOf(e))}
                  className={`${CHROME.row} rounded-md px-2 text-meta`}>Undo</button>
              )}
            </>
          )}
          {(e.kind === 'battle_start' || e.kind === 'round' || e.kind === 'battle_end') && (
            <span>{e.kind.replace('_', ' ')}{e.round != null ? ` · round ${e.round}` : ''}{e.escalation != null ? ` · die ${e.escalation}` : ''}{e.at_cap ? ' (at cap)' : ''}{e.held ? ' (held)' : ''}</span>
          )}
        </li>
      ))}
    </ol>
  )
}
