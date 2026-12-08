'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { SourceMark } from '@/components/product/SourceMark'
import {
  describeFailure,
  tableAPI,
  type CharacterRow,
  type Found,
  type Held,
  type HeldBefore,
  type Seat,
} from '@/lib/api'
import { CHROME, SOURCE, SOURCE_EDGE, SOURCE_GLYPH } from '@/lib/palette'
import { useRefetchOnFocus } from '@/lib/refetch'
import { useRuns } from '@/lib/role'

/**
 * Whose ledger this page shows depends on whose chair asked.
 *
 * `runs === true`, never `!== false`: `useRuns` is `null` while the seat
 * resolves, and that moment must land on the narrower room (see `role.ts`).
 */
export default function PartyPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)
  const runs = useRuns(campaign)

  if (runs === true) {
    return <DmParty campaign={campaign} />
  }
  return <TableParty campaign={campaign} />
}

/**
 * The DM's ledger: what the table carries now and carried before.
 *
 * Grouped by holder, because "what has Ireena got" is the common question.
 * Handing over is one action (one transaction), so an item is never left
 * nowhere. History is never deleted: dropping closes the holding. The DM can
 * mark any character's hit points here (spec §4); see `HpMark`.
 */
function DmParty({ campaign }: { campaign: string }) {
  const [held, setHeld] = useState<Held[]>([])
  const [past, setPast] = useState<{ item: string; rows: HeldBefore[] } | null>(null)
  const [giving, setGiving] = useState<Held | null>(null)
  const [adding, setAdding] = useState(false)
  const [chars, setChars] = useState<CharacterRow[]>([])
  const [failed, setFailed] = useState('')

  const load = useCallback(() => {
    tableAPI
      .inventory(campaign)
      .then((r) => setHeld(r.held))
      .catch((error) => setFailed(describeFailure(error)))
    tableAPI
      .characters(campaign)
      .then((r) => setChars(r.characters))
      .catch((error) => setFailed(describeFailure(error)))
  }, [campaign])

  useEffect(load, [load])

  // The DM's marks go stale on this screen too; `HpMark`'s `draft` keeps a
  // refetch from clobbering a mark mid-typing.
  useRefetchOnFocus(load)

  const byHolder = new Map<string, Held[]>()
  for (const one of held) {
    const key = one.holder ?? 'somebody'
    byHolder.set(key, [...(byHolder.get(key) ?? []), one])
  }

  const hand = (item: string, holder: string) => {
    tableAPI
      .give(campaign, item, holder)
      .then(() => {
        setGiving(null)
        setAdding(false)
        load()
      })
      .catch((error) => setFailed(describeFailure(error)))
  }

  const mark = (pc: string, hp: number) => {
    tableAPI
      .writeVitals(campaign, pc, { hp_current: hp })
      .then(load)
      .catch((error) => setFailed(describeFailure(error)))
  }

  return (
    <Shell campaign={campaign} section="party">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <section className="mb-8">
          <h2 className="label text-ink-faint">The table</h2>
          <ul className="mt-2 flex flex-col">
            {chars.map((c) => (
              <li
                key={c.id}
                className={`flex h-11 items-center gap-3 rounded-md px-2 ${CHROME.row}`}
              >
                <span className="text-ui text-ink">{c.name}</span>
                {/* Raw, not `atTable`: the DM gets the full address so two
                    players sharing a local part stay distinct. */}
                <span className="text-label text-ink-faint">{c.player}</span>
                <span className="ml-auto flex shrink-0 items-center gap-2">
                  <HpMark
                    value={c.vitals.hp_current}
                    max={c.vitals.hp_max}
                    onSave={(n) => mark(c.id, n)}
                  />
                </span>
              </li>
            ))}
            {chars.length === 0 && !failed && (
              <li className="py-2 text-ui text-ink-faint">No characters yet.</li>
            )}
          </ul>
        </section>

        <div className="flex items-baseline gap-3">
          <h1 className="text-title font-medium text-ink">Carried</h1>
          <button
            onClick={() => setAdding((was) => !was)}
            className="text-label text-ink-dim hover:text-ink"
          >
            {adding ? 'cancel' : 'give the party something'}
          </button>
        </div>

        {adding && (
          <Picker
            campaign={campaign}
            label="which item?"
            kind="ITEM"
            onPick={(item) => hand(item.entity_id, tableAPI.partyId(campaign))}
          />
        )}

        {failed && <p className="mt-3 text-meta text-ink-dim">⚠ {failed}</p>}

        {[...byHolder.entries()].map(([holder, items]) => (
          <section key={holder} className="mt-8">
            <h2 className="label text-ink-faint">
              {holder}
            </h2>
            <ul className="mt-2 flex flex-col">
              {items.map((one) => (
                <li
                  key={one.item_id}
                  className={`flex h-11 items-center gap-3 rounded-md px-2 ${CHROME.row} ${
                    one.plane === 'campaign' ? SOURCE_EDGE.yours : ''
                  }`}
                >
                  <Link
                    href={`/c/${campaign}/e/${encodeURIComponent(one.item_id)}`}
                    className="text-ui text-ink hover:underline"
                  >
                    {one.name}
                  </Link>
                  {one.plane === 'campaign' && (
                    <span className={`shrink-0 text-label ${SOURCE.yours}`}>
                      {SOURCE_GLYPH.yours}
                    </span>
                  )}
                  {one.since_session && (
                    <span className="text-label text-ink-faint">
                      since session {one.since_session}
                    </span>
                  )}
                  <span className="ml-auto flex shrink-0 gap-3">
                    <button
                      onClick={() =>
                        tableAPI
                          .provenance(campaign, one.item_id)
                          .then((r) => setPast({ item: one.name, rows: r.held_by }))
                          .catch(() => undefined)
                      }
                      className="text-label text-ink-faint hover:text-ink-dim"
                    >
                      before this
                    </button>
                    <button
                      onClick={() => setGiving(one)}
                      className="text-label text-ink-dim hover:text-ink"
                    >
                      hand over
                    </button>
                    <button
                      onClick={() =>
                        tableAPI
                          .drop(campaign, one.item_id, one.holder_id ?? '')
                          .then(load)
                          .catch(() => undefined)
                      }
                      className="text-label text-ink-faint hover:text-ink-dim"
                    >
                      drop
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        ))}

        {held.length === 0 && !failed && (
          <p className="mt-6 text-ui text-ink-faint">Nobody is carrying anything.</p>
        )}

        {giving && (
          <div className="mt-6">
            <p className="text-ui text-ink-dim">
              Hand {giving.name} to&hellip;{' '}
              <button
                onClick={() => setGiving(null)}
                className="text-label text-ink-faint hover:text-ink-dim"
              >
                cancel
              </button>
            </p>
            <Picker
              campaign={campaign}
              label="who takes it?"
              kind=""
              onPick={(who) => hand(giving.item_id, who.entity_id)}
              extra={{
                entity_id: tableAPI.partyId(campaign),
                name: 'The party',
                plane: 'campaign',
                labels: ['FACTION'],
                named_by_book: false,
              }}
            />
          </div>
        )}

        {past && (
          <section className="mt-8 rounded-md border border-line bg-surface/40 p-3">
            <h2 className="label text-ink-faint">
              {past.item} — every hand it passed through
            </h2>
            <ul className="mt-2 flex flex-col gap-1">
              {past.rows.map((row, i) => (
                <li key={i} className="text-ui text-ink-dim">
                  {row.holder}
                  <span className="ml-2 text-label text-ink-faint">
                    {row.until_session === null
                      ? 'has it now'
                      : row.until_session === ''
                        ? 'gave it up — nobody wrote down when'
                        : `until session ${row.until_session}`}
                  </span>
                </li>
              ))}
            </ul>
            <button
              onClick={() => setPast(null)}
              className="mt-2 text-label text-ink-faint hover:text-ink-dim"
            >
              close
            </button>
          </section>
        )}
      </div>
    </Shell>
  )
}

/**
 * The table's own view: who is seated, what the party carries, and the
 * give/drop a seat-holder may do about it.
 *
 * A player's only inventory read is `party_ledger`, so every row here is
 * already the party's: there is nothing to group by, and give is suppressed
 * per row (giving party to party would erase `since_session` and write a
 * phantom history row). The give path stays, dormant, for when a player's
 * read widens to PC-held rows. Drop asks twice because it cannot be undone
 * from this chair. The roster shows names, never emails (server-shaped,
 * `atTable` as defence in depth). Lists are sized for any table size.
 */
function TableParty({ campaign }: { campaign: string }) {
  const [seats, setSeats] = useState<Seat[]>([])
  const [held, setHeld] = useState<Held[]>([])
  const [chars, setChars] = useState<CharacterRow[]>([])
  const [giving, setGiving] = useState<Held | null>(null)
  const [dropping, setDropping] = useState<Held | null>(null)
  const [failed, setFailed] = useState('')

  const load = useCallback(() => {
    // Both failures go to `failed`: an unanswered fetch must not read as
    // "Nobody else is seated yet."
    tableAPI.seats(campaign).then((r) => setSeats(r.seats)).catch((error) => setFailed(describeFailure(error)))
    tableAPI
      .inventory(campaign)
      .then((r) => setHeld(r.held))
      .catch((error) => setFailed(describeFailure(error)))
    tableAPI
      .characters(campaign)
      .then((r) => setChars(r.characters))
      .catch((error) => setFailed(describeFailure(error)))
  }, [campaign])

  useEffect(load, [load])

  const hand = (item: string, holder: string) => {
    tableAPI
      .give(campaign, item, holder)
      .then(() => {
        setGiving(null)
        load()
      })
      .catch((error) => setFailed(describeFailure(error)))
  }

  const drop = (one: Held) => {
    tableAPI
      .drop(campaign, one.item_id, one.holder_id ?? tableAPI.partyId(campaign))
      .then(() => {
        setDropping(null)
        load()
      })
      .catch((error) => setFailed(describeFailure(error)))
  }

  return (
    <Shell campaign={campaign} section="party">
      <div className="mx-auto max-w-3xl px-6 py-12">
        <h1 className="text-title font-medium text-ink">Party</h1>

        {failed && <p className="mt-3 text-meta text-ink-dim">⚠ {failed}</p>}

        <section className="mt-8">
          <h2 className="label text-ink-faint">At the table</h2>
          <ul className="mt-2 flex flex-col">
            {seats.map((seat, index) => {
              // Both sides display-shaped the same way, so the match holds.
              const played = chars.filter(
                (c) => atTable(c.player) === atTable(seat.reader),
              )
              return (
                // Index, not `seat.reader`: shaped names can collide; the
                // server-ordered list keeps the index stable.
                <li key={index} className="py-1">
                  <div className={`flex h-9 items-center gap-3 rounded-md px-2 ${CHROME.row}`}>
                    {/* Local part, not the address; see `atTable`. */}
                    <span className="text-ui text-ink">{atTable(seat.reader)}</span>
                    <span className="label text-ink-faint">{seat.role}</span>
                  </div>
                  {played.map((c) => (
                    <div key={c.id} className="flex h-8 items-center gap-3 rounded-md px-2 pl-6">
                      <span className="text-ui text-ink-dim">{c.name}</span>
                      {c.active && played.length > 1 && (
                        <span className="text-label text-ink-faint">playing</span>
                      )}
                      <span className="ml-auto shrink-0 text-label text-ink-faint">
                        {c.vitals.hp_current} / {c.vitals.hp_max} HP
                      </span>
                    </div>
                  ))}
                </li>
              )
            })}
            {seats.length === 0 && !failed && (
              <li className="py-2 text-ui text-ink-faint">Nobody has a seat at this table yet.</li>
            )}
          </ul>
        </section>

        <section className="mt-8">
          <h2 className="label text-ink-faint">What the party carries</h2>

          <ul className="mt-2 flex flex-col">
            {held.map((one) => (
              <li
                key={one.item_id}
                className={`flex h-11 items-center gap-3 rounded-md px-2 ${CHROME.row} ${
                  one.plane === 'campaign' ? SOURCE_EDGE.yours : ''
                }`}
              >
                <Link
                  href={`/c/${campaign}/e/${encodeURIComponent(one.item_id)}`}
                  className="text-ui text-ink hover:underline"
                >
                  {one.name}
                </Link>
                {one.plane === 'campaign' && <SourceMark source="yours" />}
                {one.since_session && (
                  <span className="text-label text-ink-faint">
                    since session {one.since_session}
                  </span>
                )}
                <span className="ml-auto flex shrink-0 gap-3">
                  {/* Suppressed when the party already holds it (every row
                      today); see the docstring above. */}
                  {one.holder_id !== tableAPI.partyId(campaign) && (
                    <button
                      onClick={() => setGiving(one)}
                      className="text-label text-ink-dim hover:text-ink"
                    >
                      give
                    </button>
                  )}
                  {/* Confirm in its own row, so it is clear which item goes. */}
                  {dropping?.item_id === one.item_id ? (
                    <span className="flex shrink-0 items-baseline gap-2">
                      <span className="text-label text-ink-dim">
                        drop {one.name}?
                      </span>
                      <button
                        onClick={() => drop(one)}
                        className="text-label text-ink-dim hover:text-ink"
                      >
                        yes
                      </button>
                      <span className="text-label text-ink-faint">&middot;</span>
                      <button
                        onClick={() => setDropping(null)}
                        className="text-label text-ink-faint hover:text-ink-dim"
                      >
                        cancel
                      </button>
                    </span>
                  ) : (
                    <button
                      onClick={() => setDropping(one)}
                      className="text-label text-ink-faint hover:text-ink-dim"
                    >
                      drop
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>

          {held.length === 0 && !failed && (
            <p className="mt-6 text-ui text-ink-faint">The party is carrying nothing.</p>
          )}
        </section>

        {giving && (
          <div className="mt-6">
            <p className="text-ui text-ink-dim">
              Give {giving.name} back to&hellip;{' '}
              <button
                onClick={() => setGiving(null)}
                className="text-label text-ink-faint hover:text-ink-dim"
              >
                cancel
              </button>
            </p>
            {/* The party is the only allowed destination, so no search box
                that could offer something `_may_move` would refuse. */}
            <Picker
              campaign={campaign}
              search={false}
              onPick={(who) => hand(giving.item_id, who.entity_id)}
              extra={{
                entity_id: tableAPI.partyId(campaign),
                name: 'The party',
                plane: 'campaign',
                labels: ['FACTION'],
                named_by_book: false,
              }}
            />
          </div>
        )}
      </div>
    </Shell>
  )
}

/** Search this table's cast. `extra` prepends a row with no graph id yet
 *  (the party). `search={false}` drops the input and the network call, for
 *  a picker whose only admissible answer is `extra`. */
function Picker({
  campaign,
  label = '',
  kind = '',
  onPick,
  extra,
  search = true,
}: {
  campaign: string
  label?: string
  kind?: string
  onPick: (entity: Found) => void
  extra?: Found
  search?: boolean
}) {
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Found[]>([])

  useEffect(() => {
    if (!search || !q.trim()) return
    let cancelled = false
    tableAPI
      .search(campaign, q, kind)
      .then((r) => !cancelled && setFound(r.found))
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [search, q, campaign, kind])

  const shown = search && q.trim() ? found : []
  const rows = extra ? [extra, ...shown] : shown

  return (
    <div className="mt-3 max-w-sm rounded-md border border-line bg-surface/50 p-2">
      {search && (
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={label}
          className={`w-full rounded-md bg-overlay px-2 py-1 text-ui text-ink`}
        />
      )}
      <ul className="mt-1 flex max-h-48 flex-col overflow-y-auto">
        {rows.map((entity) => (
          <li key={entity.entity_id}>
            <button
              onClick={() => onPick(entity)}
              className="flex w-full items-baseline gap-2 rounded-md px-1.5 py-1 text-left text-ui hover:bg-overlay"
            >
              <span className="text-ink">{entity.name}</span>
              {entity.plane === 'campaign' && (
                <span className={`text-label ${SOURCE.yours}`}>
                  {SOURCE_GLYPH.yours}
                </span>
              )}
              <span className="ml-auto label text-ink-faint">
                {entity.labels.join(' ').toLowerCase()}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The DM marks one number (spec §4); conditions, death saves and notes
 *  stay in the player's own room. Same `POST /character/state`, so the
 *  player sees who moved their numbers. */
function HpMark({
  value,
  max,
  onSave,
}: {
  value: number
  max: number
  onSave: (n: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <>
      <input
        aria-label="hit points"
        value={draft ?? String(value)}
        onChange={(e) => setDraft(e.target.value)}
        // Number pad for marking damage on a phone mid-fight.
        inputMode="numeric"
        pattern="[0-9]*"
        className="w-12 rounded-md bg-overlay px-1 py-0.5 text-right text-ui text-ink"
      />
      <span className="text-label text-ink-faint">/ {max} HP</span>
      {draft !== null &&
        draft.trim() !== String(value) &&
        Number.isInteger(Number(draft)) && (
          <button
            onClick={() => {
              onSave(Number(draft))
              setDraft(null)
            }}
            className="text-label text-ink-dim hover:text-ink"
          >
            save
          </button>
        )}
    </>
  )
}

/** The name to put on a chair: the part before `@`, or the whole string.
 *
 *  The domain is contact info players didn't share by sitting down. The
 *  server already shapes this for non-DM seats; this is defence in depth.
 *  Only `TableParty` calls it: the DM's roster must show full addresses. */
function atTable(reader: string): string {
  const at = reader.indexOf('@')
  return at === -1 ? reader : reader.slice(0, at)
}
