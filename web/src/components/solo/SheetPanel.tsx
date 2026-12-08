'use client'

import { useId } from 'react'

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
  onEdit,
}: {
  system: SystemDeclaration
  values: SheetValues
  onEdit: (fields: SheetValues) => void
}) {
  const listId = useId()
  const groups: string[] = []
  for (const f of system.fields) if (!groups.includes(f.group)) groups.push(f.group)
  return (
    <div className="flex flex-col gap-3 p-3">
      <datalist id={listId}>
        {system.conditions.map((c) => <option key={c} value={c} />)}
      </datalist>
      {groups.map((group) => (
        <section key={group} className="flex flex-col gap-1.5">
          <h3 className="text-meta font-medium uppercase text-ink-faint">{group}</h3>
          {system.fields.filter((f) => f.group === group).map((field) => (
            <div key={field.name} className="flex flex-col gap-0.5">
              <span className="text-meta text-ink-dim">{field.label}</span>
              <FieldEditor field={field} label={field.label} value={values[field.name]}
                suggestions={listId} onCommit={(v) => onEdit({ [field.name]: v })} />
            </div>
          ))}
        </section>
      ))}
    </div>
  )
}
