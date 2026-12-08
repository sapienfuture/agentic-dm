'use client'

import type { SoloEvent } from '@/lib/solo'
import { ChangeLine, RollLine } from './EventViews'

/** Everything that happened, in order. An applied change can be taken back here. */
export function LogDrawer({ events, onUndo }: { events: SoloEvent[]; onUndo: (id: string) => void }) {
  return (
    <ol className="flex flex-col gap-1 p-3">
      {events.map((e) => (
        <li key={`${e.kind}${e.seq}`} className="flex items-center gap-2 text-ui">
          {e.kind === 'turn' && <span>Turn · {e.player}</span>}
          {e.kind === 'roll' && <RollLine roll={e} />}
          {e.kind === 'sheet_change' && (
            <>
              <ChangeLine change={e} />
              {e.status === 'applied' && (
                <button type="button" onClick={() => onUndo(e.id)}
                  className="rounded border border-line px-2 text-meta">Undo</button>
              )}
            </>
          )}
          {(e.kind === 'battle_start' || e.kind === 'round' || e.kind === 'battle_end') && (
            <span>{e.kind.replace('_', ' ')}{e.escalation != null ? ` · die ${e.escalation}` : ''}</span>
          )}
        </li>
      ))}
    </ol>
  )
}
