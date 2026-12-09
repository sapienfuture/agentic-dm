'use client'

import type { SheetValues, SystemDeclaration } from '@/lib/solo'
import { FieldEditor } from './FieldEditor'

/**
 * The character sheet, laid out from the system's declaration alone: groups in
 * the order the declaration lists them, one control per field by its kind.
 * An edit reports just the field that changed.
 */
export function SheetPanel({
  system,
  values,
  labels = [],
  onEdit,
}: {
  system: SystemDeclaration
  values: SheetValues
  /** States the system derived from the sheet (13th Age: staggered); shown, never decided here. */
  labels?: string[]
  onEdit: (fields: SheetValues) => void
}) {
  const groups: string[] = []
  for (const f of system.fields) if (!groups.includes(f.group)) groups.push(f.group)
  return (
    <div className="flex flex-col gap-3 p-3">
      {/* A game moment: size and weight, in ink (§8 Solo). */}
      {labels.map((label) => (
        <p key={label} className="text-ui font-semibold uppercase tracking-wide text-ink">
          ⚠ {label.toUpperCase()}
        </p>
      ))}
      {groups.map((group) => (
        <section key={group} className="flex flex-col gap-1.5">
          <h3 className="text-meta font-medium uppercase text-ink-faint">{group}</h3>
          {system.fields.filter((f) => f.group === group).map((field) => (
            <div key={field.name} className="flex flex-col gap-0.5">
              <span className="text-meta text-ink-dim">{field.label}</span>
              <FieldEditor field={field} label={field.label} value={values[field.name]}
                conditions={system.conditions} onCommit={(v) => onEdit({ [field.name]: v })} />
            </div>
          ))}
        </section>
      ))}
    </div>
  )
}
