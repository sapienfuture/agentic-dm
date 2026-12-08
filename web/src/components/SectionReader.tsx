'use client'

import { useEffect, useState } from 'react'
import type { EntityRead, SectionRead } from '@/lib/api'
import { SOURCE } from '@/lib/palette'
import { labAPI } from '@/lib/api'
import { useRuns } from '@/lib/role'
import { PaneHeader } from './ui'

/**
 * The prose behind a heading, for a person to read at a table: the scene a DM
 * wrote, one click away instead of a chat query.
 */
export function SectionReader({
  sectionId,
  campaign,
  onClose,
  onEdited,
  onJump,
  onFocus,
}: {
  sectionId: string | null
  campaign: string | null
  onClose: () => void
  onEdited?: () => void
  /** Follow a name to another section, without closing the drawer. */
  onJump: (sectionId: string) => void
  /** What the DM is now looking at, so the chat can lean on it. Follows a
     *  clicked name, so "a crew for this" means that entity's crew. */
  onFocus: (focus: { id: string; label: string }) => void
}) {
  const [section, setSection] = useState<SectionRead | null>(null)
  const [failed, setFailed] = useState('')
  //: What `section` is about. Compared against the requested id rather than
  //  cleared in the effect, so the old prose never flashes under a new heading.
  const [loadedFor, setLoadedFor] = useState<string | null>(null)
  //: An entity reached by clicking a name, shown over the section so the
  //  back arrow returns to where they were reading.
  const [entity, setEntity] = useState<EntityRead | null>(null)
  //: The edge being rejected, so its own control can say so and the rest of
  //  the list stays clickable.
  const [rejecting, setRejecting] = useState('')

  const openEntity = async (entityId: string) => {
    try {
      const found = await labAPI.entity(entityId, campaign)
      setEntity(found)
      onFocus({ id: found.entity_id, label: found.name })
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    }
  }
  //: The draft while rewriting; `null` (reading) is the default.
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!sectionId) return
    let cancelled = false
    labAPI
      .section(sectionId, campaign)
      .then((found) => {
        if (cancelled) return
        setSection(found)
        setLoadedFor(sectionId)
        setDraft(null)
        setEntity(null)
        onFocus({ id: found.section_id, label: found.heading })
        setFailed('')
      })
      .catch((error) => {
        if (!cancelled) setFailed(error instanceof Error ? error.message : String(error))
      })
    return () => {
      cancelled = true
    }
  }, [sectionId, campaign, onFocus])

  // Escape closes it, but backs out of editing first so a reflex keystroke
  // doesn't throw away a typed paragraph.
  useEffect(() => {
    if (!sectionId) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (draft !== null) setDraft(null)
      else if (entity) setEntity(null)
      else onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [sectionId, onClose, draft, entity])

  const save = async () => {
    if (draft === null || !campaign || !sectionId || saving) return
    setSaving(true)
    setFailed('')
    try {
      await labAPI.editSection(campaign, sectionId, draft)
      // The prose changed, so its relationships may have: re-derive after the
      // write. A failure here doesn't fail the edit; the words are saved.
      try {
        await labAPI.deriveEdges(campaign, sectionId)
      } catch {
        /* the edit stands; the guesses can be re-derived later */
      }
      // Re-read: `edited` is derived on the server, so don't guess it here.
      setSection(await labAPI.section(sectionId, campaign))
      setDraft(null)
      onEdited?.()
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setSaving(false)
    }
  }

  const reject = async (fromId: string, rel: string, toId: string) => {
    if (!campaign || rejecting) return
    setRejecting(toId + rel)
    try {
      await labAPI.rejectEdge(campaign, fromId, rel, toId)
      // Re-read rather than splicing: the server decides the verdict (an
      // `authored` edge is refused), so don't show one locally.
      setSection(await labAPI.section(sectionId!, campaign))
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setRejecting('')
    }
  }

  // Only shown once it is the CURRENT section's content.
  const shown = loadedFor === sectionId ? section : null
  const yours = shown?.plane === 'campaign'
  // Everything the prose names except the subject; derived, so it can't
  // drift from `shown.mentions`.
  const connected = (shown?.mentions ?? []).filter(
    (named) => named.entity_id !== shown?.describes
  )

  // A pane, the middle of three columns, so reading covers nothing.
  if (!sectionId) {
    return (
      <div className="flex h-full items-center justify-center rounded-md border border-line/60 bg-surface/20">
        <p className="max-w-xs px-6 text-center text-meta leading-relaxed text-ink-faint">
          Pick a section or something you have made. It opens here, and the
          chat leans on whatever is open.
        </p>
      </div>
    )
  }

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-md border border-line bg-surface/20">
      <PaneHeader title="Viewer" subtitle={shown?.heading ?? 'Loading…'}>
            {/* Only your own: the book is not editable and the server refuses it. */}
            {yours && draft === null && (
              <button
                onClick={() => setDraft(shown?.text ?? '')}
                className="text-ink-dim hover:text-ink"
              >
                edit
              </button>
            )}
        <button
          onClick={onClose}
          className="text-ink-faint hover:text-ink-dim"
        >
          close
        </button>
      </PaneHeader>

      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <h2
          className={`mb-2 text-body font-medium ${
            yours ? 'text-yours' : 'text-ink'
          }`}
        >
          {shown?.heading ?? 'Loading…'}
        </h2>

        {/* Whose word it is, before the prose: a DM must always tell the book
            from their own invention. */}
        <p className="mb-4 text-meta text-ink-dim">
          {yours ? (
            <>
              <span className="text-yours">Yours.</span> Written for this
              campaign — the published book does not say this.
            </>
          ) : (
            <>
              <span className="text-book">The book.</span>{' '}
              {shown?.chapter}
            </>
          )}
        </p>

        {failed && <p className="text-ui text-ink-dim">{failed}</p>}

        {entity && (
          <EntityCard
            entity={entity}
            campaign={campaign}
            onBack={() => setEntity(null)}
            onRead={(sectionId) => {
              setEntity(null)
              onJump(sectionId)
            }}
          />
        )}

        {shown && (
          <>
            {draft === null ? (
              <div className="whitespace-pre-wrap text-ui leading-relaxed text-ink">
                <Named
                  text={forReading(shown.text, shown.heading)}
                  mentions={shown.mentions}
                  onOpen={openEntity}
                />
              </div>
            ) : (
              <div>
                {/* The raw stored text, not `forReading`'s: editing a tidied copy would
                    lose what it dropped. */}
                <textarea
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  rows={16}
                  className="w-full rounded-md border border-line bg-surface/60 p-2 text-ui leading-relaxed focus:border-line"
                />
                <div className="mt-2 flex items-center gap-3 text-meta">
                  <button
                    onClick={save}
                    disabled={saving}
                    className="rounded-md bg-chrome px-3 py-1 font-medium text-ground transition-colors hover:bg-white disabled:opacity-40"
                  >
                    {saving ? 'Saving…' : 'Save'}
                  </button>
                  <button
                    onClick={() => setDraft(null)}
                    className="text-ink-dim hover:text-ink"
                  >
                    cancel (esc)
                  </button>
                  <span className="text-ink-faint">
                    The citations below were made about the original and are
                    not re-checked.
                  </span>
                </div>
              </div>
            )}

            {shown.edited && (
              <p className="mt-3 text-meta text-ink-dim">
                You edited this after it was drafted. The provenance below
                describes the original text and was not re-checked.
              </p>
            )}

            {(shown.from_canon.length > 0 ||
              shown.from_yours.length > 0 ||
              shown.from_context.length > 0 ||
              shown.invented.length > 0) && (
              <div className="mt-6 space-y-3 border-t border-line pt-4 text-meta">
                <Split
                  label="From the book"
                  items={shown.from_canon.map((c) => `${c.claim} ${c.cite}`)}
                  tone="text-book"
                />
                {/* Between the book and the conversation: sourced, not canon. Derived
                    from the cite's plane, not from what the model called it. */}
                <Split
                  label="From your own material"
                  items={shown.from_yours.map((c) => `${c.claim} ${c.cite}`)}
                  tone="text-yours"
                />
                <Split
                  label="From the table"
                  items={shown.from_context}
                  tone="text-table"
                />
                <Split
                  label="Invented"
                  items={shown.invented}
                  tone="text-invented"
                />
              </div>
            )}

            {/* Not the subject itself, which is among its own mentions. One hop
                from this section: the things it names, with their relationships
                among them underneath. */}
            {connected.length > 0 && (
              <div className="mt-6 border-t border-line pt-4">
                <div className="text-label font-medium uppercase tracking-wide text-ink-dim">
                  Connected ({connected.length})
                </div>
                <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-meta">
                  {connected.map((named) => (
                    <li key={named.entity_id}>
                      <button
                        onClick={() => openEntity(named.entity_id)}
                        className={`hover:underline ${
                          named.plane === 'campaign'
                            ? 'text-yours/90'
                            : 'text-ink-dim'
                        }`}
                      >
                        {named.name}
                      </button>
                      {named.kind && (
                        <span className="text-ink-faint"> {named.kind}</span>
                      )}
                    </li>
                  ))}
                </ul>

                {/* Guessed edges dimmed, not hidden: many are wrong, and a DM needs to
                    see which kind it is. */}
                {shown.connections.length > 0 && (
                  <ul className="mt-2 space-y-0.5 text-meta">
                    {shown.connections.map((edge, index) => (
                      <li
                        key={`${edge.from}-${edge.rel}-${edge.to_id}-${index}`}
                        className={`group/edge ${
                          edge.status === 'accepted' ? '' : 'opacity-60'
                        }`}
                      >
                        <span className="text-ink-dim">{edge.from}</span>{' '}
                        <span className="text-ink-faint">
                          {edge.rel.toLowerCase().replace(/_/g, ' ')}
                        </span>{' '}
                        <button
                          onClick={() => openEntity(edge.to_id)}
                          className={`hover:underline ${
                            edge.plane === 'campaign'
                              ? 'text-yours/90'
                              : 'text-ink'
                          }`}
                        >
                          {edge.to}
                        </button>
                        {edge.status !== 'accepted' && (
                          <span className="text-ink-faint"> · guessed</span>
                        )}
                        {/* Reject so it stays rejected (deleting let read-back propose it
                            again). Authored or accepted edges can't be rejected. */}
                        {edge.status !== 'accepted' && (
                          <button
                            onClick={() => reject(edge.from_id, edge.rel, edge.to_id)}
                            disabled={rejecting === edge.to_id + edge.rel}
                            className="ml-1 text-label text-ink-faint opacity-0 transition-opacity group-hover/edge:opacity-100 hover:text-invented"
                          >
                            {rejecting === edge.to_id + edge.rel ? '…' : 'no'}
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}

            {shown.cites.length > 0 && (
              <p className="mt-4 border-t border-line pt-3 text-meta text-ink-faint">
                Built on: {shown.cites.join(', ')}
              </p>
            )}
          </>
        )}
      </div>
    </div>
  )
}

/**
 * The stored text as a person reads it: drops a repeated first H1 and image
 * URLs. Both stay in the graph, which retrieval and citation need verbatim.
 */
export function forReading(text: string, heading: string) {
  const lines = text.split('\n')
  // Only a first heading that repeats the drawer's; a mid-section H1 stays.
  const first = lines.findIndex((line) => line.trim() !== '')
  if (first >= 0 && lines[first].replace(/^#+\s*/, '').trim() === heading.trim()) {
    lines.splice(0, first + 1)
  }
  return lines
    .map((line) => {
      // The harvested alt text is just "image"; the caption is the next line.
      return /^!\[.*?\]\(.*?\)\s*$/.test(line) ? '[illustration]' : line
    })
    .join('\n')
    .trim()
}

/**
 * The prose, with the names the graph says are in it made clickable.
 *
 * Which names comes from the mention records, not a local scan (that would
 * light up every "guard"). Matched in rendered text, not stored offsets,
 * since `forReading` shifts them. Longest first, so `Captain Saltmarrow`
 * wins over `Saltmarrow`.
 */
function Named({
  text,
  mentions,
  onOpen,
}: {
  text: string
  mentions: SectionRead['mentions']
  onOpen: (entityId: string) => void
}) {
  if (!text) return <span className="text-ink-faint">No prose.</span>
  const surfaces = [...mentions]
    .filter((m) => m.surface)
    .sort((a, b) => b.surface.length - a.surface.length)
  if (surfaces.length === 0) return <>{text}</>

  const pattern = new RegExp(
    `(${surfaces.map((m) => escapeRegExp(m.surface)).join('|')})`,
    'g',
  )
  const bySurface = new Map(surfaces.map((m) => [m.surface, m]))

  return (
    <>
      {text.split(pattern).map((piece, index) => {
        const hit = bySurface.get(piece)
        if (!hit) return <span key={index}>{piece}</span>
        return (
          <button
            key={index}
            onClick={() => onOpen(hit.entity_id)}
            title={`${hit.name}${hit.kind ? ` · ${hit.kind}` : ''}`}
            className={`underline decoration-dotted underline-offset-2 hover:decoration-solid ${
              hit.plane === 'campaign' ? 'text-yours/90' : 'text-ink'
            }`}
          >
            {piece}
          </button>
        )
      })}
    </>
  )
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function Split({
  label,
  items,
  tone,
}: {
  label: string
  items: string[]
  tone: string
}) {
  if (items.length === 0) return null
  return (
    <div>
      <div className={`font-medium ${tone}`}>
        {label} <span className="text-ink-faint">({items.length})</span>
      </div>
      <ul className="mt-1 space-y-0.5 text-ink-dim">
        {items.map((item, index) => (
          <li key={index}>· {item}</li>
        ))}
      </ul>
    </div>
  )
}

/**
 * What the graph holds about a clicked name: the record and every section
 * that names it, not prose.
 *
 * `◇ invented` is the DM's note and never shown to a player, though players
 * reach this via `/lab` and `named_by_book` is in their payload. Gate is
 * `runs === true`, never `!== false`, so `null` (unknown) and no campaign
 * fail closed.
 */
function EntityCard({
  entity,
  campaign,
  onBack,
  onRead,
}: {
  entity: EntityRead
  campaign: string | null
  onBack: () => void
  onRead: (sectionId: string) => void
}) {
  const runs = useRuns(campaign ?? '')
  const yours = entity.plane === 'campaign'
  // A canon entity no section names reads like one the book prints, so the
  // card says which. Never to a player: the same `runs === true` gate as
  // `EntityProfile.tsx` and `Portraits.tsx`.
  const unnamed = !yours && !entity.named_by_book && runs === true
  return (
    <div className="mb-5 rounded-md border border-line bg-surface/60 p-4">
      <div className="mb-2 flex items-baseline justify-between gap-4">
        <h3
          className={`text-ui font-medium ${
            yours ? 'text-yours' : 'text-ink'
          }`}
        >
          {entity.name}
          {entity.kind && (
            <span className="ml-2 label text-ink-faint">
              {entity.kind}
            </span>
          )}
        </h3>
        <button
          onClick={onBack}
          className="shrink-0 text-meta text-ink-dim hover:text-ink"
        >
          back (esc)
        </button>
      </div>

      <p className="text-meta text-ink-dim">
        {yours ? (
          <>
            <span className="text-yours">Yours.</span> Written for this
            campaign.
          </>
        ) : unnamed ? (
          <>
            {/* Invented (`palette.SOURCE`): the model supplied this name. */}
            <span className={SOURCE.invented}>Not named in the book.</span>{' '}
            {entity.labels.join(' · ').toLowerCase() || 'from extraction'}
          </>
        ) : (
          <>
            <span className="text-book">The book.</span>{' '}
            {entity.labels.join(' · ').toLowerCase() || 'named in the text'}
          </>
        )}
        {entity.role && <> — {entity.role}</>}
      </p>

      {unnamed && (
        <p className="mt-2 rounded-md border border-line bg-surface p-2 text-meta text-invented">
          No section of the book says this name. It was derived when the book
          was read, so what it connects to may well be right — but do not quote
          it as the book&apos;s wording at the table.
        </p>
      )}

      {entity.invented.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-meta text-invented">
          {entity.invented.map((line, index) => (
            <li key={index}>· {line}</li>
          ))}
        </ul>
      )}

      {entity.own_section && (
        <button
          onClick={() => onRead(entity.own_section!)}
          className="mt-3 text-meta text-ink-dim underline hover:text-ink"
        >
          read its write-up
        </button>
      )}

      {/* What each place says, not just that it does. The book first: canon
          is what a DM checks before their own additions. */}
      {entity.named_in.length > 0 && (
        <div className="mt-3 space-y-3 border-t border-line pt-2">
          {[...entity.named_in]
            .sort((a, b) => Number(a.plane === 'campaign') - Number(b.plane === 'campaign'))
            .map((where) => (
              <div key={where.section_id}>
                <button
                  onClick={() => onRead(where.section_id)}
                  className={`label hover:underline ${
                    where.plane === 'campaign'
                      ? 'text-yours/70'
                      : 'text-book'
                  }`}
                >
                  {where.heading}
                </button>
                <ul className="mt-1 space-y-0.5">
                  {where.says.map((line, index) => (
                    <li key={index} className="text-meta leading-relaxed text-ink-dim">
                      {line}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
        </div>
      )}
    </div>
  )
}
