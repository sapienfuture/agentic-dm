import type { RollEvent, SheetChangeEvent } from '@/lib/solo'

const show = (v: unknown) => (typeof v === 'object' ? JSON.stringify(v) : String(v))

/** A natural 20: the critical flag plus a kept d20 showing 20. */
const natural20 = (roll: RollEvent) =>
  roll.critical && roll.dice.some((d) => d.sides === 20 && d.kept && d.value === 20)

/**
 * One roll: the expression, each die as the server rolled it, and the total.
 * Numbers are mono; a crit stands out by size and a label, in ink (§8 Solo).
 */
export function RollLine({ roll }: { roll: RollEvent }) {
  const nat = natural20(roll)
  return (
    <div className="flex flex-wrap items-baseline gap-2 text-ui">
      <span className="text-ink-dim">{roll.who === 'tray' ? 'Tray' : 'GM'} · {roll.expression}</span>
      {roll.dice.map((d, i) => (
        <span key={i} className={`font-mono text-meta tabular-nums ${d.kept ? '' : 'line-through text-ink-faint'}`}>
          d{d.sides}: {d.value}
        </span>
      ))}
      {roll.modifier !== 0 && <span className="font-mono text-meta tabular-nums">
        {roll.modifier > 0 ? '+' : ''}{roll.modifier}</span>}
      <span className={`font-mono font-semibold tabular-nums ${nat ? 'text-title' : 'text-ui'}`}>{roll.total}</span>
      {roll.critical && <span className="label text-ink">{nat ? 'NATURAL 20 · CRIT' : 'CRIT'}</span>}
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
