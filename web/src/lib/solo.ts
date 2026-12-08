/**
 * The Solo screen's calls and shapes.
 *
 * The sheet and `/system` calls are real (PR 38). The `/solo/...` calls follow
 * piece 2's brief and are typed here so the screen can be built beside it; when
 * piece 2 posts its final shapes, this file is the one place to align.
 * Nothing here names a game's field: the declaration says what a sheet holds.
 */
import { getJSON, postTo } from '@/lib/api'

type FieldKind = 'whole' | 'text' | 'words' | 'choice' | 'records'

export interface SheetFieldDecl {
  name: string
  label: string
  kind: FieldKind
  group: string
  default: unknown
  min: number | null
  max: number | null
  max_len: number | null
  in_play: boolean
  /** Names a word list the system declares, e.g. its conditions; empty for none. */
  vocabulary: string
  choices: string[]
  subfields: SheetFieldDecl[]
}

export interface SystemDeclaration {
  key: string
  name: string
  fields: SheetFieldDecl[]
  conditions: string[]
}

export type SheetValues = Record<string, unknown>

interface Die {
  sides: number
  value: number
  kept: boolean
}

/** A finding from the GM's post-turn checks (an uncited rule, a roll with no tool call). */
interface CheckFlag {
  check: string
  detail: string
}

interface EventBase {
  id: string
  seq: number
  at: string
}

interface TurnEvent extends EventBase {
  kind: 'turn'
  player: string
  /** Null while the GM is still answering. */
  reply: string | null
  checks: CheckFlag[]
  replied_at: string | null
}

export interface RollEvent extends EventBase {
  kind: 'roll'
  who: 'gm' | 'tray'
  expression: string
  dice: Die[]
  modifier: number
  total: number
  critical: boolean
  reason: string
}

/**
 * A change is a chain: the first event (`change` null) says what was meant, and
 * later events (`change` = the first one's id) say it was applied, rejected or undone.
 */
export interface SheetChangeEvent extends EventBase {
  kind: 'sheet_change'
  status: 'proposed' | 'applied' | 'rejected' | 'undone'
  change: string | null
  pc: string
  fields: Record<string, { from: unknown; to: unknown }>
  reason: string
  source: string
  by: string
  needs_ok: string
  sheet_log: unknown
}

interface BattleEvent extends EventBase {
  kind: 'battle_start' | 'round' | 'battle_end'
  round?: number
  escalation?: number
  held?: boolean
  at_cap?: boolean
  rounds?: number
}

export type SoloEvent = TurnEvent | RollEvent | SheetChangeEvent | BattleEvent

/** The battle now, or null out of one. */
export interface Battle {
  round: number
  escalation: number
}

export interface SoloState {
  session: { id: string; campaign: string; pc: string; name: string; started_at: string }
  events: SoloEvent[]
  battle: Battle | null
  pending: SheetChangeEvent[]
}

interface TurnResult {
  events: SoloEvent[]
  battle: Battle | null
  pending: SheetChangeEvent[]
}

/** The change an event belongs to: its own id if it is the first, else the first's. */
export const rootOf = (e: SheetChangeEvent) => e.change ?? e.id

/** Each change's latest event, by the change's first id. */
export function latestByChange(events: SoloEvent[]): Map<string, SheetChangeEvent> {
  const latest = new Map<string, SheetChangeEvent>()
  for (const e of events) if (e.kind === 'sheet_change') latest.set(rootOf(e), e)
  return latest
}

export const systemOf = (campaign: string) =>
  getJSON<SystemDeclaration>(`/table/system?campaign=${encodeURIComponent(campaign)}`)

/** A manual edit: the fields as they are, beside the reason the log keeps. */
export const writeSheet = (campaign: string, pc: string, fields: SheetValues) =>
  postTo<unknown>('/table/character/state', { campaign, pc, ...fields, why: 'manual' })

const decide = (path: string) => async (campaign: string, session: string, id: string) =>
  (await postTo<{ event: SheetChangeEvent }>(path, { campaign, session, change: id })).event

export const soloAPI = {
  start: (campaign: string, pc: string) =>
    postTo<SoloState>('/solo/session', { campaign, pc }),
  turn: (campaign: string, session: string, message: string) =>
    postTo<TurnResult>('/solo/turn', { campaign, session, message }),
  roll: async (campaign: string, session: string, expression: string): Promise<RollEvent> =>
    (await postTo<{ event: RollEvent }>('/solo/roll', { campaign, session, expression })).event,
  accept: decide('/solo/accept'),
  reject: decide('/solo/reject'),
  undo: decide('/solo/undo'),
}

/** Fold new events into the log: an event seen again replaces its row; order follows seq. */
export function mergeEvents(old: SoloEvent[], incoming: SoloEvent[]): SoloEvent[] {
  const byId = new Map(old.map((e) => [e.id, e]))
  for (const e of incoming) byId.set(e.id, e)
  return [...byId.values()].sort((a, b) => a.seq - b.seq)
}

/** One stretch of a GM reply: story, or a rule quoted from a book. */
export type Voice =
  | { kind: 'story'; text: string }
  | { kind: 'book'; quote: string; cite: string }

//: A quotation directly followed by a bracketed citation, as the GM is told to
//: write a quoted rule and as `backend/agents/checks.py` reads one.
const CITED_QUOTE = /["“]([^"“”]{1,800})["”]\s*[,.;:]?\s*\[([^\]]+)\]/g
//: A section id: `book:section`, with a letter after the colon.
const SECTION_ID = /^[A-Za-z0-9][\w-]*:(?=\S*[A-Za-z])\S+$/

/**
 * Split a GM reply into the DM's voice (DESIGN.md §6): story stays plain, and a
 * quoted rule becomes a book block, but only when the server's checks passed it.
 * Those checks flag a quote that is not a verbatim slice of the section it cites
 * (`quote`) and a citation no lookup returned this turn (`citation`), each naming
 * the id; a flagged quote stays in the story, and its ⚠ line says why. A ruling
 * with no book behind it can't be told from story in the reply yet, so it is not
 * marked; the turn would need to say which words are rulings.
 */
export function voiceOf(reply: string, checks: CheckFlag[]): Voice[] {
  const flagged = checks
    .filter((c) => c.check === 'quote' || c.check === 'citation')
    .map((c) => c.detail)
  const out: Voice[] = []
  let at = 0
  const story = (text: string) => {
    const t = text.trim()
    if (t) out.push({ kind: 'story', text: t })
  }
  for (const m of reply.matchAll(CITED_QUOTE)) {
    const ids = m[2].split(/[;,]/).map((s) => s.trim())
    const trusted = ids.length > 0 && ids.every((id) => SECTION_ID.test(id))
      && !ids.some((id) => flagged.some((d) => d.includes(id)))
    if (!trusted) continue
    story(reply.slice(at, m.index))
    out.push({ kind: 'book', quote: m[1].trim(), cite: ids.join('; ') })
    at = (m.index ?? 0) + m[0].length
  }
  story(reply.slice(at))
  return out
}
