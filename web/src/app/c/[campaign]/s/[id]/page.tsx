'use client'

import { useEffect, useRef, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'

import { DraftCard } from '@/components/product/DraftCard'
import { EntityProfile } from '@/components/product/EntityProfile'
import { MaterialRail, type MaterialAction } from '@/components/product/MaterialRail'
import { Reveal } from '@/components/product/Reveal'
import { Shell } from '@/components/product/Shell'
import { StoredBlock } from '@/components/product/StoredBlock'
import { WriteBlock } from '@/components/product/WriteBlock'
import { describeFailure, labAPI, type EntityRead, type GeneratedReply, type SectionRead } from '@/lib/api'
import { EMPHASIS_MARK, readingBlocks, withEmphasis } from '@/lib/reading'
import { useRuns } from '@/lib/role'
import {
  SOURCE,
  SOURCE_EDGE,
  SOURCE_GLYPH,
  SOURCE_WORD,
} from '@/lib/palette'

/**
 * A section, read the way the book set it: the book's plates with an emerald
 * caption, names that open a popout (Escape returns), and book words in the
 * book's face (Literata) so provenance survives without colour.
 *
 * The shell section follows the seat. `runs === true`, never `!== false`:
 * `useRuns` is `null` while resolving and must land on the narrower tab.
 */
export default function SectionPage() {
  const params = useParams<{ campaign: string; id: string }>()
  const router = useRouter()
  // Decoded here because `useParams` does not, and ids carry a colon
  // (`cos:strahd-von-zarovich`) that every link encodes.
  const campaign = decodeURIComponent(params.campaign)
  const sectionId = decodeURIComponent(params.id)
  const runs = useRuns(campaign)

  const [section, setSection] = useState<SectionRead | null>(null)
  const [popout, setPopout] = useState<EntityRead | null>(null)
  const [failed, setFailed] = useState('')
  const [material, setMaterial] = useState<MaterialAction | null>(null)
  const [kept, setKept] = useState<{ title: string; body: string } | null>(null)
  const [draft, setDraft] = useState<GeneratedReply | null>(null)
  const [drafting, setDrafting] = useState(false)
  const [draftFailed, setDraftFailed] = useState('')

  // Which draft request is still wanted; a stale request whose id no longer
  // matches stops rather than landing on the screen.
  const draftRequest = useRef(0)

  // Material does not follow the DM to another scene: the popout reuses this
  // component, and a kept draft would anchor to the new `section_id`. Adjusting
  // state during render means the wrong section's material is never painted.
  const [shownSection, setShownSection] = useState(sectionId)
  if (shownSection !== sectionId) {
    setShownSection(sectionId)
    setKept(null)
    setDraft(null)
    setDraftFailed('')
    setMaterial(null)
    setDrafting(false)
  }

  useEffect(() => {
    // A pending draft for the section just left is unwanted; refs cannot be
    // written during render, so this is bumped here.
    draftRequest.current += 1
    let cancelled = false
    labAPI
      .section(sectionId, campaign)
      .then((found) => !cancelled && setSection(found))
      .catch((error) => !cancelled && setFailed(describeFailure(error)))
    return () => {
      cancelled = true
    }
  }, [sectionId, campaign])

  /** Asking for a draft responds to a click, so it is an event, not an effect. */
  const startDraft = (forSection: SectionRead) => {
    const id = (draftRequest.current += 1)
    setDrafting(true)
    setDraftFailed('')
    labAPI
      .config()
      .then((config) => {
        // Match the book from the config rather than assume the id prefix is
        // its slug; the two spellings have disagreed.
        const prefix = forSection.section_id.split(':')[0]
        const book = config.books.find((b) => b.slug.endsWith(prefix))?.slug ?? prefix
        return labAPI.generate(
          'scene',
          forSection.heading,
          config.default_model,
          config.defaults,
          book,
          campaign,
        )
      })
      .then((reply) => {
        if (draftRequest.current !== id) return
        setDraft(reply)
      })
      // Return the rail to rest and say why; a silent failure looks like a dead action.
      .catch((error) => {
        // Ignore it if the DM has moved on, or it unmounts their typing.
        if (draftRequest.current !== id) return
        setMaterial(null)
        setDraftFailed(describeFailure(error))
      })
      .finally(() => {
        if (draftRequest.current !== id) return
        setDrafting(false)
      })
  }


  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setPopout(null)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const openEntity = (entityId: string) => {
    labAPI.entity(entityId, campaign).then(setPopout).catch(() => undefined)
  }

  const yours = section?.plane === 'campaign'

  return (
    <Shell campaign={campaign} section={runs === true ? 'library' : 'log'}>
      {failed && (
        <p className="mx-auto max-w-3xl px-6 py-12 text-ui text-ink-dim">
          Could not open that section.
        </p>
      )}

      {section && (
        <div className="mx-auto grid max-w-5xl gap-8 px-6 py-12 lg:grid-cols-[42rem_1fr]">
        <article>
          {/* Whose words these are, before the words: glyph, word, and hue. */}
          <p className="label">
            {yours ? (
              <>
                <span className={SOURCE.yours}>
                  {SOURCE_GLYPH.yours} {SOURCE_WORD.yours}
                </span>{' '}
                <span className="text-ink-faint">written for this campaign</span>
              </>
            ) : (
              <>
                <span className={SOURCE.book}>
                  {SOURCE_GLYPH.book} {SOURCE_WORD.book}
                </span>{' '}
                <span className="text-ink-faint">{section.chapter}</span>
              </>
            )}
          </p>
          <h1 className="mt-2 text-title font-medium text-ink">
            {section.heading}
          </h1>

          <div className="mt-8 flex flex-col gap-6">
            {readingBlocks(section.text, section.heading).map((block, i) =>
              block.kind === 'aloud' ? (
                /* The read-aloud passage takes the book's grammar in full:
                   edge, glyph, word, and its own type step. */
                <blockquote key={i} className={`py-2 pl-4 ${SOURCE_EDGE.book}`}>
                  <p className={`label ${SOURCE.book}`}>
                    {SOURCE_GLYPH.book} read aloud
                  </p>
                  <p className="mt-2 whitespace-pre-wrap font-serif text-aloud text-ink">
                    <Named
                      text={withEmphasis(block.text)}
                      mentions={section.mentions}
                      onOpen={openEntity}
                    />
                  </p>
                </blockquote>
              ) : block.kind === 'illustration' ? (
                <figure key={i} className="my-4 plate">
                  {/* The plate bleeds to the column and fades so the caption
                      sits on the image; no frame around a printed frame. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={block.src}
                    alt={block.alt}
                    loading="lazy"
                    className="block w-full"
                  />
                  <span className="plate-scrim" />
                  <figcaption
                    className={`absolute bottom-0 left-0 px-3 py-2 label ${SOURCE.book}`}
                  >
                    {SOURCE_GLYPH.book} the book&rsquo;s art
                  </figcaption>
                </figure>
              ) : (
                <p
                  key={i}
                  className={`whitespace-pre-wrap ${
                    yours ? 'text-body text-ink' : 'font-serif text-canon text-ink'
                  }`}
                >
                  <Named
                    text={withEmphasis(block.text)}
                    mentions={section.mentions}
                    onOpen={openEntity}
                  />
                </p>
              ),
            )}
          </div>

          {kept && <StoredBlock title={kept.title} body={kept.body} />}
          {!kept && material === 'write' && (
            <WriteBlock
              campaign={campaign}
              anchor={section.section_id}
              onStored={(title, body) => {
                setKept({ title, body })
                setMaterial(null)
              }}
              onDiscard={() => setMaterial(null)}
            />
          )}
          {!kept && material === 'draft' && drafting && (
            <p className="my-6 text-ui text-ink-dim">drafting…</p>
          )}
          {!kept && draftFailed && <p className="my-6 text-label text-ink-dim">⚠ {draftFailed}</p>}
          {!kept && material === 'draft' && draft && (
            <DraftCard
              campaign={campaign}
              reply={draft}
              anchor={section.section_id}
              // The stored words, not `draft.body`: the DM's edits live in
              // the card's state.
              onStored={(title, body) => {
                setKept({ title, body })
                setMaterial(null)
                setDraft(null)
              }}
              onDiscard={() => {
                setDraft(null)
                setMaterial(null)
              }}
            />
          )}
        </article>

        {/* The rail holds the apparatus so it never interrupts reading aloud.
            Revealing an NPC is not letting the table read the book on him. */}
        {/* Not `hidden lg:block`: below `lg` the rail follows the prose. */}
        <aside>
          <Reveal
            campaign={campaign}
            target={section.section_id}
            name={section.heading}
          />
          <MaterialRail
            campaign={campaign}
            open={material}
            onOpen={(action) => {
              // A new choice clears the last error and abandons any in-flight draft.
              draftRequest.current += 1
              setDraftFailed('')
              setDrafting(false)
              // Storing is not a dead end: the next action retires `kept`.
              setKept(null)
              setMaterial(action)
              // A draft already in hand is shown again, not paid for twice.
              if (action === 'draft' && !draft) startDraft(section)
            }}
          />
        </aside>
        </div>
      )}

      {popout && (
        <div
          className="fixed inset-0 z-20 flex items-start justify-center bg-ink/40 p-6 pt-20"
          onClick={() => setPopout(null)}
        >
          <div
            // The overlay step of the ground ladder: elevation is lightness,
            // since shadows vanish on a near-black ground.
            className="max-h-[70vh] w-full max-w-md overflow-y-auto rounded-md bg-overlay p-5 lit"
            onClick={(e) => e.stopPropagation()}
          >
            <EntityProfile
              entity={popout}
              campaign={campaign}
              compact
              onOpenSection={(id) =>
                router.push(`/c/${campaign}/s/${encodeURIComponent(id)}`)
              }
            />
          </div>
        </div>
      )}
    </Shell>
  )
}

/** Turn the marked runs into real emphasis. */
function emphasise(piece: string, key: number) {
  return (
    <span key={key}>
      {piece.split(EMPHASIS_MARK).map((part, n) =>
        n % 2 === 1 ? <em key={n}>{part}</em> : part,
      )}
    </span>
  )
}

/**
 * The prose, with the names the graph says are in it made clickable. Which
 * names comes from the mention triangle, so the reader agrees with retrieval.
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
  const surfaces = [...mentions]
    .filter((m) => m.surface)
    // Longest first, so a short match cannot eat the start of a long one.
    .sort((a, b) => b.surface.length - a.surface.length)
  if (surfaces.length === 0) return <>{text}</>

  const pattern = new RegExp(
    `(${surfaces.map((m) => m.surface.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`,
    'g',
  )
  const found = new Map(surfaces.map((m) => [m.surface.toLowerCase(), m]))

  return (
    <>
      {text.split(pattern).map((piece, i) => {
        const mention = found.get(piece.toLowerCase())
        // The book's italics, marked by `withEmphasis` with an invisible separator.
        if (!mention) return piece.includes(EMPHASIS_MARK) ? emphasise(piece, i) : piece
        return (
          <button
            key={i}
            onClick={() => onOpen(mention.entity_id)}
            // The underline is the second channel: dashed for the DM's own
            // names, dotted for the book's.
            className={`underline underline-offset-2 hover:decoration-solid ${
              mention.plane === 'campaign'
                ? `decoration-dashed ${SOURCE.yours}`
                : 'decoration-dotted text-ink'
            }`}
          >
            {piece}
          </button>
        )
      })}
    </>
  )
}
