import { SOURCE, SOURCE_EDGE, SOURCE_GLYPH, SOURCE_WORD } from '@/lib/palette'

/**
 * What the DM's material becomes once in the graph, in the slot the block before
 * it held, so nothing jumps. From `DraftCard`, rose dashed ◇ re-marks to solid
 * amber ✎ in place; from `WriteBlock` only the "not stored yet" line changes.
 */
export function StoredBlock({ title, body }: { title: string; body: string }) {
  return (
    <div className={`my-6 py-2 pl-4 ${SOURCE_EDGE.yours}`}>
      <p className="label">
        <span className={SOURCE.yours}>
          {SOURCE_GLYPH.yours} {SOURCE_WORD.yours}
        </span>{' '}
        <span className="text-ink-faint">written for this campaign</span>
      </p>
      <h2 className="mt-2 text-ui font-medium text-ink">{title}</h2>
      <p className="mt-2 whitespace-pre-wrap text-body text-ink">{body}</p>
    </div>
  )
}
