'use client'

import { useEffect, useState } from 'react'

/**
 * One flip that decides whether the tool explains itself.
 *
 * Trust is never hidden: provenance splits, citations, keyword-match flags,
 * edit and collision warnings, unverified costs, `miss_reason`. Debug is how
 * a sentence was produced: tokens, anchors, search terms, depth, eviction.
 * Persisted, so a dev afternoon stays on and the table stays off.
 */
const KEY = 'agent-lab:debug'

export function useDebug(): [boolean, (next: boolean) => void] {
  // Lazy initialiser: reading storage in render breaks hydration, and in an
  // effect cascades a second render. The `window` guard keeps SSR safe.
  const [on, setOn] = useState(
    () => typeof window !== 'undefined' && window.localStorage.getItem(KEY) === '1',
  )

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // A chord too: reaching for a control is more friction than it deserves.
      if (event.key === '.' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        setOn((prior) => {
          window.localStorage.setItem(KEY, prior ? '0' : '1')
          return !prior
        })
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return [
    on,
    (next: boolean) => {
      window.localStorage.setItem(KEY, next ? '1' : '0')
      setOn(next)
    },
  ]
}
