'use client'

import { useCallback, useEffect, useState } from 'react'

import { describeFailure, tableAPI, type Sitting, type Whoami } from '@/lib/api'
import { CHROME } from '@/lib/palette'

/**
 * When the table can actually sit down.
 *
 * Silence is drawn, not summed: "two said no" and "two haven't looked" lead to
 * opposite decisions, so the unfilled remainder stays visible. No hues (they
 * are reserved for sources). A player answers for themselves; the server reads
 * the seat. The DM's `note` is drawn here, the only list of sittings.
 */
export function Sittings({ campaign, who }: { campaign: string; who: Whoami | null }) {
  const [sittings, setSittings] = useState<Sitting[]>([])
  const [on, setOn] = useState('')
  const [failed, setFailed] = useState('')

  const load = useCallback(() => {
    tableAPI
      .sittings(campaign)
      .then((r) => setSittings(r.sittings))
      // Set, not swallowed, so an empty list never reads as fact after a failed load.
      .catch((error) => setFailed(describeFailure(error)))
  }, [campaign])

  useEffect(load, [load])

  // An unidentified reader is the DM here (local case, no `ACCESS_TOKENS`),
  // matching `player.audience` and `roles.role_of`.
  const isDM = who !== null && (who.role === 'dm' || !who.identified)

  const propose = () => {
    if (!on.trim()) return
    tableAPI
      .propose(campaign, on.trim())
      .then(() => {
        setOn('')
        load()
      })
      .catch((error) => setFailed(describeFailure(error)))
  }

  const say = (sitting: string, answer: 'yes' | 'no' | 'maybe') => {
    tableAPI
      .answerSitting(campaign, sitting, answer)
      .then(load)
      .catch((error) => setFailed(describeFailure(error)))
  }

  return (
    <section>
      <h2 className="label text-ink-faint">
        When we can play
      </h2>

      {isDM && (
        <div className="mt-2 flex gap-2">
          <input
            value={on}
            onChange={(e) => setOn(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && propose()}
            // Not a date picker: the group's shorthand ("Thursday after next") is the date.
            placeholder="another evening"
            className={`min-w-0 flex-1 rounded-md bg-surface px-2 py-1 text-ui text-ink`}
          />
          <button
            onClick={propose}
            className="shrink-0 rounded-md border border-line px-2 py-1 text-ui text-ink-dim hover:text-ink"
          >
            propose
          </button>
        </div>
      )}

      <ul className="mt-3 flex flex-col gap-3">
        {sittings.map((sitting) => (
          <li key={sitting.id}>
            <div className="flex items-baseline gap-2">
              <span className="text-ui text-ink">{sitting.on}</span>
              <span className="text-label tabular-nums text-ink-faint">
                {sitting.yes} of {sitting.seated}
              </span>
              {isDM && (
                <button
                  onClick={() => tableAPI.withdraw(campaign, sitting.id).then(load)}
                  className="ml-auto text-label text-ink-faint hover:text-ink-dim"
                >
                  withdraw
                </button>
              )}
            </div>

            {sitting.note && (
              <p className="mt-1 text-ui text-ink-dim">{sitting.note}</p>
            )}

            <Bar sitting={sitting} />

            {sitting.unanswered > 0 && (
              <p className="mt-1 text-label text-ink-faint">
                {sitting.unanswered} {sitting.unanswered === 1 ? 'has' : 'have'} not
                said either way
              </p>
            )}

            {/* Answering needs an identified reader; no anonymous buttons. */}
      {who?.identified && (
              <div className="mt-1 flex gap-1">
                {(['yes', 'maybe', 'no'] as const).map((answer) => (
                  <button
                    key={answer}
                    onClick={() => say(sitting.id, answer)}
                    aria-pressed={sitting.mine === answer}
                    className={`rounded-md px-1.5 py-0.5 text-label ${
                      sitting.mine === answer
                        ? CHROME.selected
                        : 'text-ink-faint hover:text-ink-dim'
                    }`}
                  >
                    {answer}
                  </button>
                ))}
              </div>
            )}
          </li>
        ))}
        {sittings.length === 0 && !failed && (
          <li className="text-ui text-ink-faint">No evenings on the table.</li>
        )}
      </ul>

      {failed && <p className="mt-2 text-label text-ink-dim">⚠ {failed}</p>}
    </section>
  )
}

/** Three segments and an unfilled remainder. The remainder is nobody's answer,
 *  and it stays visible. */
function Bar({ sitting }: { sitting: Sitting }) {
  const total = Math.max(sitting.seated, 1)
  const width = (n: number) => `${(n / total) * 100}%`
  return (
    <div className="mt-1 flex h-1.5 w-full overflow-hidden rounded-md bg-surface">
      <span style={{ width: width(sitting.yes) }} className="bg-chrome" />
      <span style={{ width: width(sitting.maybe) }} className="bg-ink-dim" />
      <span style={{ width: width(sitting.no) }} className="bg-overlay" />
    </div>
  )
}
