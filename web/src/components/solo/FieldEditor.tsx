'use client'

import { useId, useState } from 'react'

import type { SheetFieldDecl } from '@/lib/solo'

const INPUT = 'rounded border border-line bg-ground px-1.5 py-0.5 text-ui text-ink'

interface EditorProps {
  field: SheetFieldDecl
  /** What the control is called: the field's label, or "label 2" in a list. */
  label: string
  value: unknown
  onCommit: (value: unknown) => void
  /** The system's conditions; offered only on the list whose vocabulary says so. */
  conditions: string[]
}

/** One control for one declared field, chosen by its kind alone. */
export function FieldEditor(props: EditorProps) {
  const { field } = props
  if (field.kind === 'whole') return <WholeEditor {...props} />
  if (field.kind === 'text') return <TextEditor {...props} />
  if (field.kind === 'choice') return <ChoiceEditor {...props} />
  if (field.kind === 'words') return <WordsEditor {...props} />
  return <RecordsEditor {...props} />
}

function WholeEditor({ field, label, value, onCommit }: EditorProps) {
  const current = typeof value === 'number' ? value : Number(field.default ?? 0)
  const [draft, setDraft] = useState<string | null>(null)
  // A 0-to-1 whole is a box to tick; the declaration says so by its bounds.
  if (field.min === 0 && field.max === 1) {
    return (
      <input type="checkbox" checked={current === 1} aria-label={label}
        onChange={(e) => onCommit(e.target.checked ? 1 : 0)} />
    )
  }
  const commit = () => {
    if (draft === null) return
    const n = Number(draft)
    setDraft(null)
    if (draft.trim() !== '' && Number.isInteger(n) && n !== current) onCommit(n)
  }
  return (
    <input type="number" aria-label={label} className={`${INPUT} w-20 font-mono tabular-nums`}
      min={field.min ?? undefined} max={field.max ?? undefined}
      value={draft ?? String(current)}
      onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit() }} />
  )
}

function TextEditor({ field, label, value, onCommit }: EditorProps) {
  const current = typeof value === 'string' ? value : ''
  const [draft, setDraft] = useState<string | null>(null)
  const commit = () => {
    if (draft !== null && draft !== current) onCommit(draft)
    setDraft(null)
  }
  return (
    <input type="text" aria-label={label} className={`${INPUT} w-full`}
      maxLength={field.max_len ?? undefined} value={draft ?? current}
      onChange={(e) => setDraft(e.target.value)} onBlur={commit}
      onKeyDown={(e) => { if (e.key === 'Enter') commit() }} />
  )
}

function ChoiceEditor({ field, label, value, onCommit }: EditorProps) {
  return (
    <select aria-label={label} className={INPUT}
      value={typeof value === 'string' ? value : ''} onChange={(e) => onCommit(e.target.value)}>
      {field.choices.map((c) => <option key={c} value={c}>{c}</option>)}
    </select>
  )
}

function WordsEditor({ field, label, value, onCommit, conditions }: EditorProps) {
  const words = Array.isArray(value) ? (value as string[]) : []
  const [draft, setDraft] = useState('')
  const listId = useId()
  const offered = field.vocabulary === 'conditions' ? conditions : []
  const add = () => {
    const word = draft.trim()
    setDraft('')
    if (word && !words.includes(word)) onCommit([...words, word])
  }
  return (
    <div className="flex flex-wrap items-center gap-1">
      {words.map((w) => (
        <span key={w} className="flex items-center gap-1 rounded bg-surface px-1.5 text-meta">
          {w}
          <button type="button" aria-label={`Remove ${w}`} className="text-ink-faint"
            onClick={() => onCommit(words.filter((x) => x !== w))}>×</button>
        </span>
      ))}
      <input type="text" aria-label={`Add to ${label}`} list={offered.length ? listId : undefined}
        className={`${INPUT} w-28`} value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') add() }} />
      {offered.length > 0 && (
        <datalist id={listId}>{offered.map((c) => <option key={c} value={c} />)}</datalist>
      )}
    </div>
  )
}

function RecordsEditor({ field, label, value, onCommit, conditions }: EditorProps) {
  const rows = Array.isArray(value) ? (value as Record<string, unknown>[]) : []
  const blank = Object.fromEntries(field.subfields.map((s) => [s.name, s.default]))
  const setCell = (i: number, name: string, v: unknown) =>
    onCommit(rows.map((r, j) => (j === i ? { ...r, [name]: v } : r)))
  const full = field.max_len !== null && rows.length >= field.max_len
  return (
    <div className="flex flex-col gap-1">
      {rows.map((row, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          {field.subfields.map((sub) => (
            <FieldEditor key={sub.name} field={sub} label={`${sub.label} ${i + 1}`}
              value={row[sub.name]} conditions={conditions}
              onCommit={(v) => setCell(i, sub.name, v)} />
          ))}
          <button type="button" aria-label={`Remove ${label} ${i + 1}`} className="text-ink-faint"
            onClick={() => onCommit(rows.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      <button type="button" disabled={full} className="self-start text-meta text-ink-dim"
        onClick={() => onCommit([...rows, blank])}>+ Add {label}</button>
    </div>
  )
}
