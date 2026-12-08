'use client'

import { useEffect, useState } from 'react'

import { tableAPI } from '@/lib/api'

/**
 * Which chair this browser is sitting in.
 *
 * Asked per component, not threaded through props, so no screen can forget
 * and show a player the DM's buttons. `null` until known, which is not
 * "player": callers gate on `runs === true` and show nothing meanwhile.
 * It decides what is offered, never what is allowed: the server refuses a
 * player's writes regardless.
 */
export function useRuns(campaign: string): boolean | null {
  const [runs, setRuns] = useState<boolean | null>(null)

  useEffect(() => {
    if (!campaign) return
    tableAPI
      .whoami(campaign)
      // An unidentified reader runs the table (`ACCESS_TOKENS` unset = one
      // person at their own machine). A failed call hides controls.
      .then((who) => setRuns(who.identified ? who.role === 'dm' : true))
      .catch(() => setRuns(false))
  }, [campaign])

  return runs
}
