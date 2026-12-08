'use client'

import { useEffect, useRef, useState } from 'react'

import { WhatWeKnow } from '@/components/product/WhatWeKnow'

//: What counts as "in the dialog" for Tab to cycle through.
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'

/**
 * The table's memory, one keystroke from wherever you are (spec §5).
 *
 * Wraps `WhatWeKnow`, so its retrieval-only promise (`/api/table/ask` quotes
 * what the table has been shown, no model) is made once and also said on
 * screen. The `window` listener is removed on unmount. It is a dialog: focus
 * moves to the input, Tab is trapped inside, and closing restores focus.
 */
export function AskOverlay({ campaign }: { campaign: string }) {
  const [open, setOpen] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  // Where focus came from, so closing can put it back; a ref, never rendered.
  const returnFocusTo = useRef<HTMLElement | null>(null)

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      // Cmd on macOS, Ctrl everywhere else.
      if (e.key === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault()
        returnFocusTo.current = document.activeElement as HTMLElement | null
        setOpen(true)
        return
      }
      if (e.key === 'Escape') {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  // Focus moves in when the panel exists and back out when it closes, by any
  // route (shortcut, close button, Escape).
  useEffect(() => {
    if (open) {
      panelRef.current?.querySelector<HTMLElement>('input')?.focus()
      return
    }
    returnFocusTo.current?.focus()
    returnFocusTo.current = null
  }, [open])

  // A focus trap: Tab and Shift+Tab cycle within the panel, not the room
  // behind it.
  function trapTab(e: React.KeyboardEvent) {
    if (e.key !== 'Tab' || !panelRef.current) return
    const focusable = panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)
    if (focusable.length === 0) return
    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }

  if (!open) return null

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 pt-24">
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label="What we know"
        onKeyDown={trapTab}
        className="w-full max-w-xl rounded-lg border border-line bg-surface p-6 lit"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-ui font-medium text-ink">What we know</h2>
            {/* The promise on its face: no model in the loop. */}
            <p className="mt-0.5 text-meta text-ink-faint">
              Quoted, not generated -- this only repeats what your table has
              already been shown.
            </p>
          </div>
          <button
            onClick={() => setOpen(false)}
            className="shrink-0 text-meta text-ink-faint hover:text-ink-dim"
          >
            close
          </button>
        </div>

        <div className="mt-4">
          <WhatWeKnow campaign={campaign} />
        </div>
      </div>
    </div>
  )
}
