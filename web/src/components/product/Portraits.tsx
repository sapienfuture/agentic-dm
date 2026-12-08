'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { describeFailure, tableAPI, type Portrait } from '@/lib/api'
import { useRuns } from '@/lib/role'
import { CHROME, SOURCE, SOURCE_GLYPH } from '@/lib/palette'

/** A draft nobody has kept. Lives only in the browser; the draft route stores nothing. */
type Draft = { prompt: string; generator: string; image: string }

/**
 * The pictures of an entity, each saying where it came from. `origin` is
 * `plane` for pixels: a printed face and an imagined one never render alike,
 * so the mark sits on the picture in the same four hues.
 *
 * The empty slot stays unremarkable; a generate button on every one would make
 * invention ambient. Actions appear on the full profile, never the popout.
 */

const ORIGIN_HUE: Record<string, string> = {
  book: SOURCE.book,
  uploaded: SOURCE.yours,
  generated: SOURCE.invented,
}

/** The same four marks as everywhere else: an image's provenance is a sentence's. */
const ORIGIN_GLYPH: Record<string, string> = {
  book: SOURCE_GLYPH.book,
  uploaded: SOURCE_GLYPH.yours,
  generated: SOURCE_GLYPH.invented,
}

/** A kind mark for an entity nobody has pictured. */
export function kindMark(labels: string[]): string {
  if (labels.includes('NPC')) return '☙'
  if (labels.includes('LOCATION')) return '⌂'
  // Not `◇`, which means "a model invented this".
  if (labels.includes('ITEM')) return '⬡'
  if (labels.includes('MONSTER')) return '✦'
  return '·'
}

export function Portraits({
  entityId,
  campaign,
  labels,
  compact = false,
}: {
  entityId: string
  campaign: string
  labels: string[]
  /** The popout. Shows the face and nothing you could press. */
  compact?: boolean
}) {
  const [found, setFound] = useState<Portrait[]>([])
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const [draft, setDraft] = useState<Draft | null>(null)
  const [note, setNote] = useState('')
  const file = useRef<HTMLInputElement>(null)
  // A player sees the picture and none of the machinery (upload, imagine).
  const runs = useRuns(campaign)

  const load = useCallback(() => {
    tableAPI
      .portraits(entityId, campaign)
      .then((r) => setFound(r.portraits))
      // No pictures and a down API look the same; neither merits an error here.
      .catch(() => undefined)
  }, [entityId, campaign])

  useEffect(load, [load])

  const primary = found[0]
  const size = compact ? 'h-14 w-14' : 'h-24 w-24'

  const onPick = (chosen: File | undefined) => {
    if (!chosen) return
    setBusy(true)
    setFailed('')
    tableAPI
      .upload(campaign, chosen)
      .then((asset) => tableAPI.portray(campaign, entityId, asset.id))
      .then(() => {
        setBusy(false)
        load()
      })
      .catch((error) => {
        setBusy(false)
        setFailed(describeFailure(error))
      })
  }

  const imagine = () => {
    setBusy(true)
    setFailed('')
    tableAPI
      .draftPortrait(campaign, entityId, note)
      .then((made) => {
        setBusy(false)
        setDraft(made)
      })
      .catch((error) => {
        setBusy(false)
        setFailed(describeFailure(error))
      })
  }

  const keep = () => {
    if (!draft) return
    setBusy(true)
    tableAPI
      .keepPortrait({ campaign, entityId, ...draft })
      .then(() => {
        setBusy(false)
        setDraft(null)
        setNote('')
        load()
      })
      .catch((error) => {
        setBusy(false)
        setFailed(describeFailure(error))
      })
  }

  return (
    <div className="flex shrink-0 flex-col gap-2">
      <div
        className={`${size} relative overflow-hidden rounded-md border border-line bg-surface/60`}
      >
        {primary ? (
          // A plain `<img>`: content-addressed bytes from our own API, already
          // immutable; `next/image` cannot know the origin at build time.
          /* eslint-disable-next-line @next/next/no-img-element */
          <img
            src={tableAPI.assetURL(primary.id)}
            alt=""
            className="h-full w-full object-cover"
          />
        ) : (
          <div
            className="flex h-full w-full items-center justify-center text-title text-ink-faint"
            aria-hidden
          >
            {kindMark(labels)}
          </div>
        )}

        {primary && (
          // The mark is on the picture, in hue and glyph, never on hover.
          <span
            className={`absolute inset-x-0 bottom-0 bg-ground/80 px-1 py-0.5 text-center text-label leading-tight ${
              ORIGIN_HUE[primary.origin] ?? 'text-ink-dim'
            }`}
          >
            {ORIGIN_GLYPH[primary.origin] ?? ''} {primary.caption}
          </span>
        )}
      </div>

      {!compact && runs === true && (
        <>
          {found.length > 1 && (
            <div className="flex flex-wrap gap-1">
              {found.slice(1).map((p) => (
                <span key={p.id} title={p.caption}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={tableAPI.assetURL(p.id)}
                    alt={p.caption}
                    className="h-8 w-8 rounded-md border border-line object-cover"
                  />
                </span>
              ))}
            </div>
          )}

          <input
            ref={file}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/gif"
            className="hidden"
            onChange={(event) => onPick(event.target.files?.[0])}
          />
          {/* Housekeeping, not the screen's primary action. */}
          <button
            onClick={() => file.current?.click()}
            disabled={busy}
            className="text-left text-meta text-ink-dim hover:text-ink disabled:opacity-40"
          >
            {busy ? 'working…' : found.length ? 'another picture' : 'add a picture'}
          </button>

          {/* Imagining is quieter: under the upload, on the full profile only. */}
          {/* A control is not a source: the picture is marked invented, the button is chrome. */}
          <button
            onClick={imagine}
            disabled={busy}
            className="text-left text-meta text-ink-dim hover:text-ink disabled:opacity-40"
          >
            {busy ? '…' : 'imagine one'}
          </button>

          {draft && (
            <div className="flex w-36 flex-col gap-1 rounded-md border border-line bg-surface/60 p-1.5">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={`data:image/png;base64,${draft.image}`}
                alt="a suggested portrait, not yet kept"
                className="w-full rounded-md"
              />
              {/* Nothing stored yet, and the words say so. */}
              <p className={`label ${SOURCE.invented}`}>
                {SOURCE_GLYPH.invented} imagined — not kept yet
              </p>
              <div className="flex gap-2">
                <button
                  onClick={keep}
                  disabled={busy}
                  className={`rounded-md px-3 py-1 text-ui ${CHROME.primary}`}
                >
                  keep it
                </button>
                <button
                  onClick={() => setDraft(null)}
                  className="text-label text-ink-faint hover:text-ink-dim"
                >
                  discard
                </button>
              </div>
            </div>
          )}

          {!draft && (
            <input
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="anything to add?"
              // The book's sentences are already in the prompt; this only refines.
              className={`w-36 rounded-md bg-surface px-1.5 py-0.5 text-label text-ink-dim`}
            />
          )}
          {failed && (
            <p className="max-w-[9rem] text-label leading-tight text-ink-dim">
              ⚠ {failed}
            </p>
          )}
        </>
      )}
    </div>
  )
}
