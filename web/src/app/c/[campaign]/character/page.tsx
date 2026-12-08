'use client'

import Link from 'next/link'
import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { describeFailure, tableAPI, type CharacterOne, type CharacterRow } from '@/lib/api'
import { CHROME } from '@/lib/palette'
import { useRefetchOnFocus } from '@/lib/refetch'
import { humanizeWhen } from '@/lib/when'

//: A condition is a chip, not a paragraph. Hand-synced with the backend's
//: `characters.CONDITION_MAX_LEN`; a mismatch only makes the client refuse earlier.
const CONDITION_MAX_LEN = 24

//: A name becomes a URL segment and a graph id. Hand-synced with the backend's
//: `characters.NAME_MAX_LEN`; generous, since a name is a player's prose.
const NAME_MAX_LEN = 80

/**
 * The live state is the room: what changes at the table (HP, temp, hit dice,
 * death saves, conditions, notes); the sheet stays on D&D Beyond.
 *
 * When the last writer was not the reader, the room says who (`by_me` is
 * server-side; display names cannot be compared here). The switcher appears
 * only with something to switch, and offers only `mine` rows.
 *
 * An identified, unseated DM gets a pointer to the Party room instead of a mint
 * door that always 400s (no `:Player` node to match). `whoami`, not `useRuns`:
 * the open deployment's unidentified reader can mint, and a seated DM too.
 */
export default function CharacterPage() {
  const params = useParams<{ campaign: string }>()
  const campaign = decodeURIComponent(params.campaign)

  const [mine, setMine] = useState<CharacterRow[] | null>(null)
  const [one, setOne] = useState<CharacterOne | null>(null)
  const [failed, setFailed] = useState('')
  const [dmWithoutSeat, setDmWithoutSeat] = useState<boolean | null>(null)

  useEffect(() => {
    if (!campaign) return
    tableAPI
      .whoami(campaign)
      .then((who) => setDmWithoutSeat(who.identified && who.role === 'dm'))
      .catch(() => setDmWithoutSeat(false))
  }, [campaign])

  const load = useCallback(() => {
    tableAPI
      .characters(campaign)
      .then((r) => {
        const own = r.characters.filter((c) => c.mine)
        setMine(own)
        const active = own.find((c) => c.active) ?? own[0]
        if (active) {
          tableAPI.character(campaign, active.id).then(setOne).catch(() => undefined)
        } else {
          setOne(null)
        }
      })
      .catch((error) => setFailed(describeFailure(error)))
  }, [campaign])

  useEffect(load, [load])

  // Refetch on focus/visibility so a player never does arithmetic on a stale
  // number and overwrites the DM's write; unsaved drafts survive (see below).
  useRefetchOnFocus(load)

  const write = (patch: Record<string, number | string[] | string>) => {
    if (!one) return
    tableAPI
      .writeVitals(campaign, one.id, patch)
      .then(load)
      .catch((error) => setFailed(describeFailure(error)))
  }

  const choose = (pc: string) => {
    tableAPI
      .chooseCharacter(campaign, pc)
      .then(load)
      .catch((error) => setFailed(describeFailure(error)))
  }

  return (
    <Shell campaign={campaign} section="character">
      <div className="mx-auto max-w-3xl px-6 py-12">
        {failed && <p className="mb-3 text-meta text-ink-dim">⚠ {failed}</p>}

        {mine !== null && mine.length === 0 && dmWithoutSeat === true && (
          <RunsTheTable campaign={campaign} />
        )}
        {mine !== null && mine.length === 0 && dmWithoutSeat === false && (
          <Mint campaign={campaign} onMade={load} />
        )}

        {one && (
          <>
            <div className="flex items-baseline gap-3">
              <h1 className="text-title font-medium text-ink">{one.name}</h1>
              {/* Only the alternatives; the H1 already names the active one. */}
              {mine !== null && mine.length > 1 && (
                <span className="flex gap-2">
                  {mine
                    .filter((c) => c.id !== one.id)
                    .map((c) => (
                      <button
                        key={c.id}
                        onClick={() => choose(c.id)}
                        className="text-label text-ink-faint hover:text-ink-dim"
                      >
                        {c.name}
                      </button>
                    ))}
                </span>
              )}
            </div>

            {/* Who moved my numbers, only when it was not you; exact time in `title`. */}
            {one.by && !one.by_me && (
              <p className="mt-1 text-meta text-ink-faint" title={one.at || undefined}>
                last changed by {one.by}
                {one.at ? ` · ${humanizeWhen(one.at)}` : ''}
              </p>
            )}

            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
              <NumberTile
                label="current HP"
                shown={`${one.vitals.hp_current} / ${one.vitals.hp_max}`}
                value={one.vitals.hp_current}
                onSave={(n) => write({ hp_current: n })}
              />
              <NumberTile
                label="max HP"
                value={one.vitals.hp_max}
                onSave={(n) => write({ hp_max: n })}
              />
              <NumberTile
                label="temp HP"
                value={one.vitals.temp}
                onSave={(n) => write({ temp: n })}
              />
              <NumberTile
                label="hit dice left"
                value={one.vitals.hit_dice_left}
                onSave={(n) => write({ hit_dice_left: n })}
              />
              <NumberTile
                label="death saves ✓"
                value={one.vitals.saves_ok}
                onSave={(n) => write({ saves_ok: n })}
              />
              <NumberTile
                label="death saves ✗"
                value={one.vitals.saves_fail}
                onSave={(n) => write({ saves_fail: n })}
              />
            </div>

            <Conditions
              conditions={one.vitals.conditions}
              onChange={(next) => write({ conditions: next })}
            />

            <Notes notes={one.vitals.notes} onSave={(text) => write({ notes: text })} />
          </>
        )}
      </div>
    </Shell>
  )
}

/** One number, edited in place. Save appears once the draft is a whole number
 *  that differs from the graph. */
function NumberTile({
  label,
  value,
  shown,
  onSave,
}: {
  label: string
  value: number
  shown?: string
  onSave: (n: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <div className="rounded-md border border-line bg-surface/40 p-3">
      <p className="label text-ink-faint">{label}</p>
      {shown && <p className="mt-1 text-ui text-ink">{shown}</p>}
      <div className="mt-1 flex items-center gap-2">
        <input
          aria-label={label}
          value={draft ?? String(value)}
          onChange={(e) => setDraft(e.target.value)}
          // A number pad on a phone; `type="text"` avoids the spinner arrows.
          inputMode="numeric"
          pattern="[0-9]*"
          className="w-16 rounded-md bg-overlay px-2 py-1 text-ui text-ink"
        />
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
      </div>
    </div>
  )
}

function Conditions({
  conditions,
  onChange,
}: {
  conditions: string[]
  onChange: (next: string[]) => void
}) {
  const [adding, setAdding] = useState('')
  return (
    <section className="mt-6">
      <h2 className="label text-ink-faint">Conditions</h2>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {conditions.map((c) => (
          <span
            key={c}
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-ui text-ink ${CHROME.row}`}
          >
            {c}
            <button
              aria-label={`clear ${c}`}
              onClick={() => onChange(conditions.filter((x) => x !== c))}
              className="text-label text-ink-faint hover:text-ink-dim"
            >
              ×
            </button>
          </span>
        ))}
        <input
          aria-label="add condition"
          value={adding}
          placeholder="add…"
          maxLength={CONDITION_MAX_LEN}
          onChange={(e) => setAdding(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== 'Enter' || !adding.trim()) return
            const next = adding.trim().toLowerCase()
            setAdding('')
            // Dedupe on add, case-insensitively: removal filters by value, so
            // values must be unique. The backend's `_clean` dedupes too.
            if (conditions.some((c) => c.toLowerCase() === next)) return
            onChange([...conditions, next])
          }}
          className="w-24 rounded-md bg-overlay px-2 py-1 text-ui text-ink"
        />
      </div>
    </section>
  )
}

function Notes({ notes, onSave }: { notes: string; onSave: (text: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  return (
    <section className="mt-6">
      <h2 className="label text-ink-faint">Notes</h2>
      <textarea
        aria-label="notes"
        value={draft ?? notes}
        onChange={(e) => setDraft(e.target.value)}
        rows={4}
        className="mt-2 w-full rounded-md bg-overlay px-2 py-1 text-ui text-ink"
      />
      {draft !== null && draft !== notes && (
        <button
          onClick={() => {
            onSave(draft)
            setDraft(null)
          }}
          className="text-label text-ink-dim hover:text-ink"
        >
          save
        </button>
      )}
    </section>
  )
}

/** What an unseated DM gets instead of a door that always 400s: a pointer to
 *  the Party room, where this table's numbers live for a DM. */
function RunsTheTable({ campaign }: { campaign: string }) {
  return (
    <div className="max-w-sm">
      <h1 className="text-title font-medium text-ink">You run this table</h1>
      <p className="mt-1 text-ui text-ink-dim">
        This room holds a player&apos;s own character. Yours would need a seat
        at this table, and running it does not seat you at it -- mark hit
        points for anyone here from the{' '}
        <Link href={`/c/${campaign}/party`} className="text-ink hover:text-chrome">
          Party room
        </Link>{' '}
        instead.
      </p>
    </div>
  )
}

/** The empty state is a door, not a wall: the seat's first character is made
 *  right here, and the server makes it active. */
function Mint({ campaign, onMade }: { campaign: string; onMade: () => void }) {
  const [name, setName] = useState('')
  const [hpMax, setHpMax] = useState('')
  const [failed, setFailed] = useState('')
  return (
    <div className="max-w-sm">
      <h1 className="text-title font-medium text-ink">Your character</h1>
      <p className="mt-1 text-ui text-ink-dim">
        Nobody yet. The sheet stays on D&amp;D Beyond — this room keeps what
        changes at the table.
      </p>
      {failed && <p className="mt-2 text-meta text-ink-dim">⚠ {failed}</p>}
      <label className="mt-4 block text-label text-ink-faint" htmlFor="pc-name">
        name
      </label>
      <input
        id="pc-name"
        aria-label="name"
        value={name}
        onChange={(e) => setName(e.target.value)}
        maxLength={NAME_MAX_LEN}
        className="mt-1 w-full rounded-md bg-overlay px-2 py-1 text-ui text-ink"
      />
      <label className="mt-3 block text-label text-ink-faint" htmlFor="pc-hp">
        max HP
      </label>
      <input
        id="pc-hp"
        aria-label="max HP"
        value={hpMax}
        onChange={(e) => setHpMax(e.target.value)}
        inputMode="numeric"
        pattern="[0-9]*"
        className="mt-1 w-24 rounded-md bg-overlay px-2 py-1 text-ui text-ink"
      />
      <button
        onClick={() =>
          tableAPI
            .createCharacter(campaign, name.trim(), Number(hpMax))
            .then(onMade)
            .catch((error) => setFailed(describeFailure(error)))
        }
        disabled={!name.trim() || !Number.isInteger(Number(hpMax)) || Number(hpMax) < 1}
        className="mt-4 rounded-md border border-line px-3 py-1 text-ui text-ink hover:bg-overlay disabled:opacity-40"
      >
        Make your character
      </button>
    </div>
  )
}
