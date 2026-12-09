import type { RollEvent, SheetChangeEvent } from '@/lib/solo'

const show = (v: unknown) => (typeof v === 'object' ? JSON.stringify(v) : String(v))

/** One roll: the expression, each die as the server rolled it, and the total. */
export function RollLine({ roll }: { roll: RollEvent }) {
  return (
    <div className="flex flex-wrap items-baseline gap-2 text-ui">
      <span className="text-ink-dim">{roll.who === 'tray' ? 'Tray' : 'GM'} · {roll.expression}</span>
      {roll.dice.map((d, i) => (
        <span key={i} className={`text-meta ${d.kept ? '' : 'line-through text-ink-faint'}`}>
          d{d.sides}: {d.value}
        </span>
      ))}
      {roll.modifier !== 0 && <span className="text-meta">
        {roll.modifier > 0 ? '+' : ''}{roll.modifier}</span>}
      <span className="font-medium">{roll.total}</span>
      {roll.critical && <span className="text-meta">critical</span>}
      {roll.reason && <span className="text-meta text-ink-faint">{roll.reason}</span>}
    </div>
  )
}

/** One sheet change: what moved, and its state spelled out, never colour alone. */
export function ChangeLine({
  change,
  labels,
  status = change.status,
}: {
  change: SheetChangeEvent
  labels: Record<string, string>
  /** Overrides the event's own status, to show a change's present state. */
  status?: string
}) {
  const moves = Object.entries(change.fields)
    .map(([name, d]) => `${labels[name] ?? name}: ${show(d.from)} → ${show(d.to)}`)
    .join('; ')
  return (
    <div className="text-ui">
      {moves}
      <span className="ml-2 text-meta text-ink-faint">
        {status}{change.needs_ok ? ` · needs your OK: ${change.needs_ok}` : ''}
        {change.reason ? ` · ${change.reason}` : ''}
      </span>
    </div>
  )
}
