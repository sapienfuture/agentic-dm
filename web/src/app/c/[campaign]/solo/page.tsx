'use client'

import { useParams } from 'next/navigation'
import { useEffect, useRef, useState } from 'react'

import { DiceTray } from '@/components/solo/DiceTray'
import { EscalationBar } from '@/components/solo/EscalationBar'
import { LogDrawer } from '@/components/solo/LogDrawer'
import { SheetPanel } from '@/components/solo/SheetPanel'
import { SoloChat } from '@/components/solo/SoloChat'
import { Shell } from '@/components/product/Shell'
import { describeFailure, tableAPI } from '@/lib/api'
import { useSheetSaves } from '@/lib/sheetSaves'
import {
  mergeEvents, soloAPI, systemOf, writeSheet,
  type Battle, type SheetValues, type SoloEvent, type SystemDeclaration,
} from '@/lib/solo'

/**
 * Solo play: chat with the GM on the left, your sheet on the right, the dice
 * tray and the escalation die below, and a log drawer of everything in order.
 * The server rolls every die and decides what a change does; this page only
 * shows it, and sends your edits.
 */
export default function SoloPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [system, setSystem] = useState<SystemDeclaration | null>(null)
  const pcRef = useRef('')
  const [status, setStatus] = useState<string[]>([])
  const [session, setSession] = useState('')
  const [events, setEvents] = useState<SoloEvent[]>([])
  const [battle, setBattle] = useState<Battle | null>(null)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [logOpen, setLogOpen] = useState(false)

  const { values, load: loadSheet, edit: saveSheet } = useSheetSaves<SheetValues>({
    read: async () => {
      const c = await tableAPI.character(campaign, pcRef.current)
      setStatus(c.labels ?? [])
      return c.vitals as unknown as SheetValues
    },
    write: (fields) => writeSheet(campaign, pcRef.current, fields),
    onError: (e) => setFailed(describeFailure(e)),
  })

  useEffect(() => {
    let alive = true
    const open = async () => {
      const [decl, roster] = await Promise.all([systemOf(campaign), tableAPI.characters(campaign)])
      const hero = roster.characters.find((c) => c.active) ?? roster.characters[0]
      if (!hero) throw new Error('There is no character at this table yet. Make one on the Character page.')
      pcRef.current = hero.id
      const [, started] = await Promise.all([loadSheet(), soloAPI.start(campaign, hero.id)])
      if (!alive) return
      setSystem(decl); setSession(started.session.id); setEvents(started.events); setBattle(started.battle)
    }
    open().catch((e) => alive && setFailed(describeFailure(e)))
    return () => { alive = false }
  }, [campaign, loadSheet])

  // Run one action, fold in what the server says happened, and re-read the sheet.
  const act = async (go: () => Promise<SoloEvent[]>) => {
    setBusy(true); setFailed('')
    try {
      const fresh = await go()
      setEvents((old) => mergeEvents(old, fresh))
      await loadSheet()
    } catch (e) {
      const message = describeFailure(e)
      setFailed(message)
      // A turn can commit tool writes before the GM fails. Never resend it.
      const [log, sheet] = await Promise.allSettled([soloAPI.log(campaign, session), loadSheet()])
      if (log.status === 'fulfilled') {
        setEvents((old) => mergeEvents(old, log.value.events))
        setBattle(log.value.battle)
      }
      if (log.status === 'rejected' || sheet.status === 'rejected') {
        setFailed(`${message} Could not refresh all game state. Reload before continuing.`)
      }
    } finally {
      setBusy(false)
    }
  }

  const edit = (fields: SheetValues) => {
    setFailed('')
    return saveSheet(fields)
  }

  const roll = async (expression: string) => {
    const event = await soloAPI.roll(campaign, session, expression)
    setEvents((old) => mergeEvents(old, [event]))
    return event
  }

  const labels = Object.fromEntries((system?.fields ?? []).map((f) => [f.name, f.label]))

  return (
    <Shell campaign={campaign} section="solo">
      <div className="flex h-full min-h-0 flex-col">
        {failed && <p role="alert" className="border-b border-line px-3 py-2 text-ui">{failed}</p>}
        <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[1fr_22rem]">
          <section aria-label="Chat" className="min-h-0 border-r border-line">
            {!session && !failed && <p aria-live="polite" className="p-3 text-ui text-ink-dim">Opening Solo…</p>}
            {session && <SoloChat events={events} busy={busy} campaign={campaign}
              labels={labels}
              onSend={(text) => act(async () => {
                const result = await soloAPI.turn(campaign, session, text)
                setBattle(result.battle)
                return result.events
              })}
              onAccept={(id) => act(async () => [await soloAPI.accept(campaign, session, id)])}
              onReject={(id) => act(async () => [await soloAPI.reject(campaign, session, id)])} />}
          </section>
          <section aria-label="Sheet" className="min-h-0 overflow-y-auto">
            {system && <SheetPanel system={system} values={values} labels={status} onEdit={edit} />}
          </section>
        </div>
        <div className="flex shrink-0 flex-wrap items-center border-t border-line">
          {session && <DiceTray onRoll={roll} />}
          <EscalationBar battle={battle} />
          <button type="button" className="ml-auto mr-3 text-ui text-ink-dim"
            onClick={() => setLogOpen((o) => !o)}>{logOpen ? 'Hide log' : 'Show log'}</button>
        </div>
        {logOpen && (
          <div className="max-h-56 shrink-0 overflow-y-auto border-t border-line">
            <LogDrawer events={events} labels={labels}
              onUndo={(id) => act(async () => [await soloAPI.undo(campaign, session, id)])} />
          </div>
        )}
      </div>
    </Shell>
  )
}
