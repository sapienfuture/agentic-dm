'use client'

import { useCallback, useState } from 'react'
import type { ClusterPlan, GeneratedReply, OrderRow } from '@/lib/api'
import { labAPI } from '@/lib/api'
import { ClusterReview } from './ClusterReview'

/**
 * One draft, with its three sources kept apart, and the button that is the gate.
 *
 * Canon, conversation and invention are separate lists a DM reads before
 * approving, never one blended paragraph. Nothing is in the graph until Store.
 */
//: Kinds that contain things, so asking for their cast makes sense.
//: Mirrors `CLUSTER_KINDS` in `dm_agent`.
const CAN_CONTAIN = new Set(['quest', 'scene', 'encounter'])

//: Kinds that are a position in the running order (a quest spans it).
const PLAYS_SOMEWHERE = new Set(['scene', 'encounter'])


export function GenerationCard({
  card,
  campaign,
  order,
  onStored,
  onDiscard,
  onRevise,
  book,
  busy: revising,
}: {
  card: GeneratedReply
  campaign: string | null
  order: OrderRow[]
  /** Which book the session reads, for the retrieval that grounds a
   *  cast asked for after the fact. */
  book: string
  onStored?: () => void
  /** Throw the draft away; nothing was written, so this is all of it. */
  onDiscard?: () => void
  /** Ask again with one change. Absent where the answer has nowhere to go
     *  (the chat card is a transcript message). */
  onRevise?: (note: string) => void
  busy?: boolean
}) {
  const [body, setBody] = useState(card.body)
  // An expansion starts unplaced, matching `expand` on the server: a
  // write-up is not a scene. Unless it is an episode (scene or encounter),
  // which is a position by definition.
  const [anchor, setAnchor] = useState(
    card.expands && !PLAYS_SOMEWHERE.has(card.kind) ? '' : (card.anchor ?? ''),
  )
  const [busy, setBusy] = useState(false)
  const [stored, setStored] = useState('')
  const [failed, setFailed] = useState('')
  const [plan, setPlan] = useState<ClusterPlan | null>(null)
  const [clusterBody, setClusterBody] = useState<Record<string, unknown> | null>(null)

  // Stable across renders: `ClusterReview`'s effect depends on it, and an
  // inline arrow re-planned (a POST to `/homebrew/plan-cluster`) every render.
  const onClusterPlanned = useCallback(
    (next: ClusterPlan | null, body: Record<string, unknown>) => {
      setPlan(next)
      setClusterBody(body)
    },
    [],
  )
  //: A cast asked for after the draft, held beside the card so the card
  //  stays what the model returned.
  const [found, setFound] = useState<GeneratedReply | null>(null)
  const [finding, setFinding] = useState(false)

  const shown = found ?? card

  const findCast = async () => {
    if (finding) return
    setFinding(true)
    setFailed('')
    try {
      // The body as it now stands: the DM has usually edited the prose.
      const cast = await labAPI.findElements(
        body, shown.subject, shown.kind, book, campaign, card.model ?? '',
      )
      setFound({ ...card, elements: cast.elements, edges: cast.edges })
      if (!cast.elements?.length) {
        setFailed('Nothing in it that the graph would mint as its own thing.')
      }
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setFinding(false)
    }
  }
  const isCluster = (shown.elements?.length ?? 0) > 0
  // A draft about something existing takes the expand path; minting would
  // raise `AlreadyStored`.
  const isExpansion = Boolean(card.expands)
  // A rewrite replaces: storing a revision edits the section it revises
  // (minting would hit `AlreadyStored`), so it needs no anchor.
  const isRevision = Boolean(card.revises)
  // A collision is a question only a person can answer, so it blocks the write.
  const blocked = isCluster && plan !== null && !plan.storable

  const edited = body.trim() !== card.body.trim()
  //: What to change, while a DM types it. A revision keeps the shape and
  //  changes one thing; hand-editing keeps the citations.
  const [note, setNote] = useState('')

  const store = async () => {
    if (!campaign || busy) return
    setBusy(true)
    setFailed('')
    try {
      // A cluster posts the payload the review built, with the edited body laid
      // over it, so what is written is what was shown.
      const common = {
        campaign,
        kind: card.kind,
        title: card.title,
        body,
        generated_body: card.body,
        from_canon: card.from_canon,
        from_yours: card.from_yours ?? [],
        invented: card.invented,
        from_context: card.from_context ?? [],
        sources: card.sources,
        anchor: anchor || null,
        model: card.model,
      }
      const result = isRevision
        ? await labAPI
            .editSection(campaign, card.revises!, body)
            .then((r) => ({ entity_id: r.section_id }))
        : isExpansion
        ? await labAPI.expand({ ...common, entity_id: card.expands })
        : isCluster
        ? await labAPI.storeCluster({ ...(clusterBody ?? {}), body })
        : await labAPI.store({
            campaign,
            kind: card.kind,
            title: card.title,
            body,
            generated_body: card.body,
            from_canon: card.from_canon,
        from_yours: card.from_yours ?? [],
            invented: card.invented,
            from_context: card.from_context ?? [],
            sources: card.sources,
            anchor: anchor || null,
            model: card.model,
          })
      setStored(result.entity_id)
      // A new node is read back like an edited one: the graph should hold what
      // the prose says, not only what the manifest declared.
      const section = (result as { section_id?: string }).section_id
      if (campaign && section) {
        try {
          await labAPI.deriveEdges(campaign, section)
        } catch {
          /* stored is stored; the guesses can be re-derived later */
        }
      }
      onStored?.()
    } catch (error) {
      setFailed(error instanceof Error ? error.message : String(error))
    } finally {
      setBusy(false)
    }
  }

  if (card.error) {
    return (
      <div className="rounded-md border border-line bg-surface p-3 text-ui">
        <p className="text-ink-dim">
          The {card.kind} draft failed: {card.error}
        </p>
      </div>
    )
  }

  return (
    <div className="rounded-md border border-line bg-surface/[0.03] p-3">
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h3 className="text-ui font-medium text-yours">{card.title}</h3>
        <span className="shrink-0 text-meta uppercase tracking-wide text-ink-faint">
          draft {card.kind}
        </span>
      </div>

      <textarea
        value={body}
        onChange={(e) => setBody(e.target.value)}
        rows={7}
        className="w-full rounded-md border border-line bg-surface/60 p-2 text-ui leading-relaxed focus:border-line"
      />
      {onRevise && (
        <div className="mt-2 flex items-center gap-2">
          <input
            value={note}
            onChange={(event) => setNote(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && note.trim() && !revising) {
                onRevise(note.trim())
                setNote('')
              }
            }}
            placeholder="Same again, but… (make her older, lose the storm)"
            className="min-w-0 flex-1 rounded-md border border-line bg-surface/60 px-2 py-1 text-meta focus:border-line"
          />
          <button
            onClick={() => {
              if (!note.trim() || revising) return
              onRevise(note.trim())
              setNote('')
            }}
            disabled={!note.trim() || revising}
            className="shrink-0 rounded-md border border-line px-2 py-1 text-meta text-ink-dim hover:text-yours disabled:opacity-40"
          >
            {revising ? 'writing…' : 'again'}
          </button>
        </div>
      )}

      {/* Nothing re-checks a body after a person edits it. */}
      {edited && (
        <p className="mt-1 text-meta text-ink-dim">
          Edited. The citations below were made about the original text and are
          not re-checked.
        </p>
      )}

      <div className="mt-3 space-y-2 text-meta">
        {/* Four sources, four hues, no two adjacent: green book, amber yours,
            blue table, rose invention (nothing behind it). Yours and invented
            must never be near-identical shades. */}
        <Provenance
          label="From the book"
          hint="Each cites a passage. A pointer for you to check, not a proof."
          items={card.from_canon.map((c) => `${c.claim} ${c.cite}`)}
          tone="text-book"
        />
        {(card.from_yours?.length ?? 0) > 0 && (
          <Provenance
            label="From your own material"
            hint="Cited, but to a section you wrote — not to the book."
            items={(card.from_yours ?? []).map((c) => `${c.claim} ${c.cite}`)}
            tone="text-yours"
          />
        )}
        {(card.from_context?.length ?? 0) > 0 && (
          <Provenance
            label="From this conversation"
            hint="Taken from what you said at the table, not from the book."
            items={card.from_context ?? []}
            tone="text-table"
          />
        )}
        <Provenance
          label="Invented"
          hint="The model supplied these. Nothing in the book says them."
          items={card.invented}
          tone="text-invented"
        />
      </div>

      {campaign && isCluster && (
        <ClusterReview
          card={shown}
          campaign={campaign}
          anchor={anchor}
          onPlan={onClusterPlanned}
        />
      )}

      {campaign && isRevision && (
        <div className="mt-3 border-t border-line pt-3">
          <div className="flex items-center gap-3">
            <button
              onClick={store}
              disabled={busy || !!stored}
              className="rounded-md bg-chrome px-3 py-1 text-meta font-medium text-ground transition-colors hover:bg-white disabled:opacity-40"
            >
              {stored ? 'Replaced' : busy ? 'Replacing…' : 'Replace what you have'}
            </button>
            <span className="text-meta text-ink-dim">
              Rewrites the section in place. It keeps its position, its
              citations and everything pointing at it.
            </span>
          </div>
          {failed && <p className="mt-2 text-meta text-ink-dim">{failed}</p>}
        </div>
      )}

      {campaign && !isRevision ? (
        <div className="mt-3 border-t border-line pt-3">
          <label className="block text-meta text-ink-dim">
            {card.expands
              ? 'Where it goes in your running order (a write-up usually goes nowhere)'
              : 'Where it goes in your running order'}
            {/* Chips for the shortlist: the answer is usually one of these, and
                `suggest_anchor`'s score-based default is often not the right beat.
                The full list stays in the select below. */}
            {writtenAgainst(card, order).length > 0 && (
              <div className="mt-1 flex flex-wrap gap-1">
                {writtenAgainst(card, order).map((row) => (
                  <button
                    key={`chip-${row.section_id}`}
                    onClick={() => setAnchor(row.section_id)}
                    className={`rounded-full border px-2 py-0.5 text-label transition-colors ${
                      anchor === row.section_id
                        ? 'border-line bg-overlay text-ink'
                        : 'border-line text-ink-dim hover:border-line hover:text-ink-dim'
                    }`}
                  >
                    {row.heading}
                  </button>
                ))}
              </div>
            )}
            <select
              value={anchor}
              onChange={(e) => setAnchor(e.target.value)}
              className="mt-1 w-full rounded-md border border-line bg-surface px-2 py-1 text-meta text-ink"
            >
              <option value="">Nowhere in particular</option>
              {/* The passages this was written against, first: `suggest_anchor`
                  ranks by mentions, so it picks the destination over the journey.
                  No better guess is available, so the DM picks the beat. */}
              {writtenAgainst(card, order).length > 0 && (
                <optgroup label="○ Written against">
                  {writtenAgainst(card, order).map((row) => (
                    <option key={`src-${row.section_id}`} value={row.section_id}>
                      after {row.heading}
                    </option>
                  ))}
                </optgroup>
              )}
              {/* Grouped by adventure, this scene's first: a flat list spans books
                  that share no continuity. */}
              {groupByChapter(order, card.relevant_chapters ?? []).map((group) => (
                <optgroup
                  key={group.chapter}
                  label={`${group.relevant ? '● ' : ''}${prettyChapter(group.chapter)}`}
                >
                  {group.rows.map((row) => (
                    <option key={row.section_id} value={row.section_id}>
                      after {row.heading}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            {card.anchor && anchor === card.anchor && (
              <span className="mt-1 block text-label text-ink-dim">
                Suggested from the passages this draft was written against.
              </span>
            )}
          </label>

          <div className="mt-2 flex items-center gap-3">
            <button
              onClick={store}
              disabled={busy || !!stored || blocked}
              className="rounded-md bg-chrome px-3 py-1 text-meta font-medium text-ground transition-colors hover:bg-white disabled:opacity-40"
            >
              {stored ? 'Stored' : busy ? 'Storing…' : 'Store in my campaign'}
            </button>
            {stored && (
              <span className="text-meta text-ink-dim">
                Written as <code className="text-ink-dim">{stored}</code>
              </span>
            )}
            {/* Named, not merely disabled: a greyed button with no reason is a dead end. */}
            {blocked && (
              <span className="text-meta text-ink-dim">
                Resolve the name{plan!.collisions.length === 1 ? '' : 's'} above first.
              </span>
            )}

            {/* Ask the draft what is in it: the write-time pass looks for things to
                mint and goes quiet when the cast already exists. */}
            {!stored && !isCluster && CAN_CONTAIN.has(shown.kind) && (
              <button
                onClick={findCast}
                disabled={finding || busy}
                className="text-meta text-ink-dim underline-offset-2 transition-colors hover:text-ink hover:underline disabled:opacity-40"
              >
                {finding ? 'reading…' : 'find what it contains'}
              </button>
            )}

            {/* Nothing was written, so this is the whole of discarding. */}
            {!stored && onDiscard && (
              <button
                onClick={onDiscard}
                className="ml-auto text-meta text-ink-faint transition-colors hover:text-invented"
              >
                discard
              </button>
            )}
          </div>
          {failed && <p className="mt-2 text-meta text-ink-dim">{failed}</p>}
        </div>
      ) : campaign ? null : (
        <p className="mt-3 border-t border-line pt-3 text-meta text-ink-dim">
          Pick a table on the left to store this. Canon-only sessions have
          nowhere to put it.
        </p>
      )}
    </div>
  )
}

/**
 * The sections this generation cited, as anchor options: only those in the
 * DM's running order, since a citation can point at a skipped section.
 */
function writtenAgainst(card: GeneratedReply, order: OrderRow[]) {
  const inOrder = new Map(
    order.filter((r) => r.origin === 'canon' && !r.skipped).map((r) => [r.section_id, r]),
  )
  const seen = new Set<string>()
  return (card.sources ?? [])
    .filter((s) => s.type === 'canon' && !seen.has(s.source) && seen.add(s.source))
    .map((s) => inOrder.get(s.source))
    .filter((row): row is OrderRow => Boolean(row))
}

/**
 * The running order as chapters, with the ones this generation is about first
 * (`relevant` comes from its own retrieval, heaviest first).
 */
function groupByChapter(order: OrderRow[], relevant: string[]) {
  const groups = new Map<string, OrderRow[]>()
  for (const row of order) {
    if (row.origin !== 'canon' || row.skipped) continue
    const chapter = row.chapter || 'elsewhere'
    if (!groups.has(chapter)) groups.set(chapter, [])
    groups.get(chapter)!.push(row)
  }
  const rank = new Map(relevant.map((chapter, index) => [chapter, index]))
  return [...groups.entries()]
    .map(([chapter, rows]) => ({
      chapter,
      rows,
      relevant: rank.has(chapter),
    }))
    .sort((a, b) => {
      const left = rank.get(a.chapter) ?? Number.MAX_SAFE_INTEGER
      const right = rank.get(b.chapter) ?? Number.MAX_SAFE_INTEGER
      return left - right
    })
}

/** `prisoner-13` reads as `Prisoner 13` in a menu a person is scanning. */
function prettyChapter(slug: string) {
  return slug
    .split('-')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ')
}

function Provenance({
  label,
  hint,
  items,
  tone,
}: {
  label: string
  hint: string
  items: string[]
  tone: string
}) {
  return (
    <div>
      <div className={`font-medium ${tone}`}>
        {label} <span className="text-ink-faint">({items.length})</span>
      </div>
      <p className="text-ink-faint">{hint}</p>
      {items.length > 0 && (
        <ul className="mt-1 space-y-0.5 text-ink-dim">
          {items.map((item, index) => (
            <li key={index}>· {item}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
