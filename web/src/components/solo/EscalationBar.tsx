import type { Battle } from '@/lib/solo'

/** The round and the escalation die, drawn only while a battle is on. */
export function EscalationBar({ battle }: { battle: Battle | null }) {
  if (!battle) return null
  return (
    <p className="px-3 text-ui">
      Round {battle.round} · Escalation die: {battle.escalation}
    </p>
  )
}
