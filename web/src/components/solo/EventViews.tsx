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
      {roll.reason && <span className="text-meta text-ink-faint">{roll.reason}</span>}
    </div>
  )
}

/** One sheet change, with its state spelled out: never colour alone. */
export function ChangeLine({ change }: { change: SheetChangeEvent }) {
  return (
    <div className="text-ui">
      {change.label}: {show(change.from)} → {show(change.to)}
      <span className="ml-2 text-meta text-ink-faint">
        {change.status}{change.reason ? ` · ${change.reason}` : ''}
      </span>
    </div>
  )
}
