'use client'

import { useRuns } from '@/lib/role'
import { CHROME, SOURCE, SOURCE_GLYPH } from '@/lib/palette'

export type MaterialAction = 'write' | 'draft'

/**
 * Where a DM starts making something, beside Reveal: both act about the text,
 * not on it. Withheld from players, since an edit control undermines the
 * screen's claim that this is the book's, even though the endpoint refuses.
 */
export function MaterialRail({
  campaign,
  open,
  onOpen,
}: {
  campaign: string
  open: MaterialAction | null
  onOpen: (action: MaterialAction | null) => void
}) {
  const runs = useRuns(campaign)
  if (runs !== true) return null

  const actions: [MaterialAction, string][] = [
    ['write', 'write a scene here'],
    ['draft', 'draft it for me'],
  ]

  return (
    <section className="mt-4 border-t border-line pt-4">
      <h2 className={`label ${SOURCE.yours}`}>
        {SOURCE_GLYPH.yours} your material
      </h2>
      <ul className="mt-2 flex flex-col">
        {actions.map(([action, label]) => (
          <li key={action}>
            <button
              onClick={() => onOpen(open === action ? null : action)}
              aria-pressed={open === action}
              className={`flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-ui ${CHROME.row} ${
                open === action ? CHROME.selected : 'text-ink-dim'
              }`}
            >
              <span className="text-ink-faint">+</span>
              {label}
            </button>
          </li>
        ))}
        {/* Present, dimmed, and honest about not working yet; not a button. */}
        <li className="flex items-center gap-2 px-1.5 py-1 text-ui text-ink-faint">
          <span>+</span>
          add someone
          <span className="ml-auto text-label">not yet</span>
        </li>
      </ul>
    </section>
  )
}
