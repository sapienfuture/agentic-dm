'use client'

import { useCallback, useEffect, useState } from 'react'

import { describeFailure, tableAPI, type Grant } from '@/lib/api'
import { useRuns } from '@/lib/role'
import { CHROME } from '@/lib/palette'

/**
 * Whether the table has been told about this, on the thing itself.
 *
 * Concealing removes the grant, not what anybody already read, which is why
 * the default is "not shown" and the copy says so. No hue: an audience is
 * not a source.
 */
export function Reveal({
  campaign,
  target,
  name,
}: {
  campaign: string
  target: string
  name: string
}) {
  const [grant, setGrant] = useState<Grant | null>(null)
  const [ready, setReady] = useState(false)
  const [alias, setAlias] = useState('')
  const [naming, setNaming] = useState(false)
  const [failed, setFailed] = useState('')
  // What the table knows is the DM's decision, so only the DM gets the control.
  const runs = useRuns(campaign)

  const load = useCallback(() => {
    tableAPI
      .revealed(campaign)
      .then((r) => {
        setGrant(r.revealed.find((g) => g.id === target) ?? null)
        setReady(true)
      })
      // A player gets no control at all: the route refuses them, and the right
      // interface is nothing, not an error banner.
      .catch(() => setReady(false))
  }, [campaign, target])

  useEffect(load, [load])

  if (!ready || runs !== true) return null

  const act = (call: Promise<unknown>) =>
    call
      .then(() => {
        setNaming(false)
        setAlias('')
        load()
      })
      .catch((error) => setFailed(describeFailure(error)))

  return (
    <div className="flex flex-col gap-1">
      {/* Stacked, not a row: it also sits in the narrow reader rail. */}
      <div className="flex flex-col items-start gap-2">
        <span className="text-meta text-ink-faint">
          {grant
            ? grant.as_name
              ? `Your table knows this as “${grant.as_name}”.`
              : 'Your table knows about this.'
            : 'Your table has not been told about this.'}
        </span>
        {grant ? (
          <button
            onClick={() => act(tableAPI.conceal(campaign, target))}
            className="label text-ink-dim hover:text-ink"
          >
            take it back
          </button>
        ) : (
          <div className="flex flex-col items-start gap-1">
            <button
              onClick={() => act(tableAPI.tellTable(campaign, target))}
              // An action, not a selection: `CHROME.selected` would read as toggled on.
              className={`rounded-md px-3 py-1 text-ui ${CHROME.primary}`}
            >
              tell them
            </button>
            <button
              onClick={() => setNaming((was) => !was)}
              className="text-meta text-ink-faint hover:text-ink-dim"
            >
              under another name
            </button>
          </div>
        )}
      </div>

      {naming && (
        <div className="flex gap-2">
          <input
            autoFocus
            value={alias}
            onChange={(e) => setAlias(e.target.value)}
            onKeyDown={(e) =>
              e.key === 'Enter' &&
              alias.trim() &&
              act(tableAPI.tellTable(campaign, target, alias.trim()))
            }
            // How a party actually meets somebody: the coachman for three
            // sessions before Strahd.
            placeholder={`what they call ${name}`}
            className={`min-w-0 flex-1 rounded-md bg-surface px-2 py-0.5 text-label text-ink`}
          />
          <button
            onClick={() => alias.trim() && act(tableAPI.tellTable(campaign, target, alias.trim()))}
            className={`shrink-0 rounded-md px-2 py-1 text-ui ${CHROME.selected}`}
          >
            tell them that
          </button>
        </div>
      )}

      {grant && (
        <p className="text-meta leading-tight text-ink-faint">
          Taking it back hides it from here on. It does not unsay it.
        </p>
      )}

      {failed && <p className="text-label text-ink-dim">⚠ {failed}</p>}
    </div>
  )
}
