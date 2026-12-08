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

interface CheckFlag {
  kind: string
  message: string
}

interface EventBase {
  seq: number
  at: string
}

interface TurnEvent extends EventBase {
  kind: 'turn'
  player: string
  gm: string
  flags: CheckFlag[]
}

export interface RollEvent extends EventBase {
  kind: 'roll'
  who: 'gm' | 'tray'
  expression: string
  dice: Die[]
  modifier: number
  total: number
  reason: string
}

type ChangeStatus = 'proposed' | 'applied' | 'rejected' | 'undone'

export interface SheetChangeEvent extends EventBase {
  kind: 'sheet_change'
  id: string
  status: ChangeStatus
  field: string
  label: string
  from: unknown
  to: unknown
  reason: string
}

interface BattleEvent extends EventBase {
  kind: 'battle_start' | 'round' | 'battle_end'
  /** The escalation die, where the system has one. */
  escalation?: number | null
}

export type SoloEvent = TurnEvent | RollEvent | SheetChangeEvent | BattleEvent

export interface SoloSession {
  session: string
  events: SoloEvent[]
}

/** The escalation die now: the last battle event says, and an ended battle has none. */
export function escalationNow(events: SoloEvent[]): number | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i]
    if (e.kind === 'battle_end') return null
    if (e.kind === 'battle_start' || e.kind === 'round') return e.escalation ?? null
  }
  return null
}

export const systemOf = (campaign: string) =>
  getJSON<SystemDeclaration>(`/table/system?campaign=${encodeURIComponent(campaign)}`)

/** A manual edit: the fields as they are, beside the reason the log keeps. */
export const writeSheet = (campaign: string, pc: string, fields: SheetValues) =>
  postTo<unknown>('/table/character/state', { campaign, pc, ...fields, why: 'manual' })

const change = (path: string) => (campaign: string, session: string, id: string) =>
  postTo<{ events: SoloEvent[] }>(path, { campaign, session, change: id })

export const soloAPI = {
  start: (campaign: string, pc: string) =>
    postTo<SoloSession>('/solo/start', { campaign, pc }),
  turn: (campaign: string, session: string, text: string) =>
    postTo<{ events: SoloEvent[] }>('/solo/turn', { campaign, session, text }),
  roll: async (campaign: string, session: string, expression: string): Promise<RollEvent> =>
    (await postTo<{ event: RollEvent }>('/solo/roll', { campaign, session, expression })).event,
  accept: change('/solo/accept'),
  reject: change('/solo/reject'),
  undo: change('/solo/undo'),
}

const keyOf = (e: SoloEvent) => (e.kind === 'sheet_change' ? `change:${e.id}` : `seq:${e.seq}`)

/** Fold new events into the log: a change seen again (accepted, undone) replaces its old row. */
export function mergeEvents(old: SoloEvent[], incoming: SoloEvent[]): SoloEvent[] {
  const byKey = new Map(old.map((e) => [keyOf(e), e]))
  for (const e of incoming) byKey.set(keyOf(e), e)
  return [...byKey.values()].sort((a, b) => a.seq - b.seq)
}
