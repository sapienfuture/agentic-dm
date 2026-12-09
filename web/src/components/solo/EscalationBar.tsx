import type { Battle } from '@/lib/solo'

/**
 * The round and the escalation die, drawn only while a battle is on. A game
 * moment stands out by size and weight, in ink (DESIGN.md §8 Solo): a large
 * bordered mono numeral, never a hue. The whole line is read once, from the
 * screen-reader text; the drawn parts are hidden from it.
 */
export function EscalationBar({ battle }: { battle: Battle | null }) {
  if (!battle) return null
  return (
    <p className="flex items-center gap-2 px-3">
      <span className="sr-only">Round {battle.round} · Escalation die: {battle.escalation}</span>
      <span aria-hidden="true" className="label text-ink-dim">Round</span>
      <span aria-hidden="true" className="font-mono text-ui tabular-nums">{battle.round}</span>
      <span aria-hidden="true" className="label ml-2 text-ink-dim">Escalation</span>
      <span aria-hidden="true" data-die
        className="grid h-10 w-10 place-items-center rounded-md border-2 border-ink font-mono text-title font-semibold tabular-nums text-ink">
        {battle.escalation}
      </span>
    </p>
  )
}
