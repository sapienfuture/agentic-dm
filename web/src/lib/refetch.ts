'use client'

import { useEffect } from 'react'

/**
 * Bring a stale room current when somebody looks at it again (`focus`, plus
 * `visibilitychange` for tab switches that fire no focus).
 *
 * It does not version writes, so two simultaneous editors can still lose an
 * update; that is a write-contract choice. Not clobbering a pending edit is the
 * caller's job: keep unsaved drafts in local state, not derived from the fetch.
 */
export function useRefetchOnFocus(load: () => void) {
  useEffect(() => {
    function onFocus() {
      load()
    }
    function onVisible() {
      if (document.visibilityState === 'visible') load()
    }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [load])
}
