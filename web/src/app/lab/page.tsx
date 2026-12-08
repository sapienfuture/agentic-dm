'use client'

import { useCallback, useEffect, useState } from 'react'
import { ChatPane } from '@/components/ChatPane'
import { RunningOrder } from '@/components/RunningOrder'
import { Group, Panel, Separator } from 'react-resizable-panels'

import { Door } from '@/components/Door'
import { SectionReader } from '@/components/SectionReader'
import { Setup } from '@/components/Setup'
import { useDebug } from '@/lib/debug'
import { YourMaterial } from '@/components/YourMaterial'
import { SpendChip, type Running } from '@/components/Meters'
import { TooltipProvider } from '@/components/ui'
import {
  auth,
  labAPI,
  sessionId,
  type CampaignInfo,
  type Cost,
  type Depth,
  type GeneratedReply,
  type LabConfig,
  type Usage,
} from '@/lib/api'


/** Used only until `/lab/config` answers; the server's real defaults come
 *  from `canon_context.Depth`, matching the eval harness. */
const FALLBACK_DEPTH: Depth = {
  passages: 8,
  max_edges: 12,
  include_proposed: true,
  passage_width: 'section',
}

const ZERO: Running = { calls: 0, input: 0, output: 0, usd: 0, unverified: false }

function accumulate(running: Running, usage: Usage, cost: Cost): Running {
  return {
    calls: running.calls + 1,
    input: running.input + usage.input,
    output: running.output + usage.output,
    // A missing price adds nothing rather than guessing, and `unverified`
    // records that the total is now partly built on unchecked numbers.
    usd: running.usd + (cost.usd ?? 0),
    unverified: running.unverified || !cost.verified,
  }
}

export default function Lab() {
  const [config, setConfig] = useState<LabConfig | null>(null)
  const [failed, setFailed] = useState('')
  //: Whether the API has refused us. Starts `null` (unknown), not false, so
  //  book text never flashes at someone who may not be allowed to see it.
  // This browser's own conversation id, stable across renders.
  const [session] = useState(sessionId)
  const [locked, setLocked] = useState<boolean | null>(null)
  const [model, setModel] = useState('')
  const [book, setBook] = useState('')
  const [campaign, setCampaign] = useState<string | null>(null)
  const [campaigns, setCampaigns] = useState<CampaignInfo[]>([])
  //: Bumped when the chain changes so the panel re-reads it; the order is
  //  derived from the graph, never mirrored in React state.
  const [orderVersion, setOrderVersion] = useState(0)
  //: A draft raised from the material panel; it lands in the chat pane so
  //  there is one review surface.
  const [raised, setRaised] = useState<GeneratedReply | null>(null)
  //: Which section a DM is reading.
  const [reading, setReading] = useState<string | null>(null)
  //: Setup is once per session and too tall for the rail, so it sits one
  //  click away (switching book or table resets the conversation anyway).
  const [setupOpen, setSetupOpen] = useState(false)
  //: What the DM is looking at, biasing chat retrieval. Held here so it
  //  outlives the drawer; cleared explicitly, never by unmount.
  const [focus, setFocus] = useState<{ id: string; label: string } | null>(null)
  const [debug, setDebug] = useDebug()
  const [depth, setDepth] = useState<Depth>(FALLBACK_DEPTH)
  const [running, setRunning] = useState<Running>(ZERO)

  //: Callable again by the door, so opening it needs no remount.
  const open = useCallback(() => {
    labAPI
      .config()
      .then((c) => {
        setLocked(false)
        setConfig(c)
        setModel(c.default_model)
        // The first book the graph holds; a hardcoded slug would outlive the book.
        setBook(c.books[0]?.slug ?? '')
        setDepth(c.defaults ?? FALLBACK_DEPTH)
        labAPI.campaigns().then((r) => setCampaigns(r.campaigns)).catch(() => undefined)
      })
      // A 401 is not "API unreachable": `onRefused` has already set `locked`.
      .catch((e) => {
        const message = e instanceof Error ? e.message : String(e)
        if (!message.includes('401')) setFailed(message)
      })
  }, [])

  useEffect(() => {
    // Registered before the first request, so its 401 raises the door.
    auth.onRefused(() => setLocked(true))
    auth.load()
    open()
  }, [open])

  const noteChainChanged = useCallback(() => setOrderVersion((v) => v + 1), [])

  const spend = (reply: { usage: Usage; cost: Cost }) =>
    setRunning((r) => accumulate(r, reply.usage, reply.cost))

  const resetSession = async () => {
    setRunning(ZERO)
    await labAPI.reset(session).catch(() => undefined)
  }

  if (locked) {
    return <Door onOpened={open} />
  }

  if (failed) {
    return (
      <div className="p-8">
        <h1 className="mb-2 text-title">Agent Lab</h1>
        <p className="text-ui text-ink-dim">⚠ Could not reach the API: {failed}</p>
        <p className="mt-2 text-ui text-ink-dim">
          Start the backend with{' '}
          <code className="text-ink-dim">
            uv run uvicorn backend.api.main:app --reload
          </code>
          .
        </p>
      </div>
    )
  }

  // `locked === null` is the round trip still in flight, and lands here.
  if (!config) {
    return <div className="p-8 text-ui text-ink-faint">Loading…</div>
  }

  const here = config.books.find((b) => b.slug === book)

  return (
    <TooltipProvider>
      <div className="flex h-full flex-col">
        {/* Identity, spend and the flip: true of the whole screen. The book
            and table must stay visible, not editable. */}
        <header className="flex shrink-0 items-baseline gap-4 border-b border-line px-6 py-3">
          <h1 className="text-body font-medium">Agent Lab</h1>
          <button
            onClick={() => setSetupOpen(true)}
            className="text-meta text-ink-dim hover:text-ink"
          >
            {here ? here.title : 'no books loaded'}
            <span className="text-ink-faint"> · </span>
            {campaigns.find((c) => c.slug === campaign)?.name ?? 'canon only'}
            <span className="text-ink-faint"> · </span>
            {model}
          </button>
          <div className="ml-auto flex items-baseline gap-4">
            <SpendChip running={running} onReset={resetSession} debug={debug} />
            <button
              onClick={() => setDebug(!debug)}
              className={`text-meta ${debug ? 'text-ink' : 'text-ink-faint hover:text-ink-dim'}`}
              title="Show how answers were produced (⌘.)"
            >
              debug
            </button>
          </div>
        </header>

        {/* Three resizable panes, not tabs: explorer, viewer, chat, so all
            three stay visible. */}
        <Group orientation="horizontal" className="min-h-0 flex-1 p-4">
          <Panel defaultSize="20%" minSize="14%">
            <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden">
              <RunningOrder
                campaign={campaign}
                refreshKey={orderVersion}
                onRead={setReading}
              />
              <YourMaterial
                campaign={campaign}
                refreshKey={orderVersion}
                onDraft={setRaised}
                onRead={setReading}
              />
            </div>
          </Panel>

          <Separator className="mx-1.5 w-1.5 rounded-md bg-overlay transition-colors hover:bg-ink-faint" />

          <Panel defaultSize="46%" minSize="24%">
            <SectionReader
              sectionId={reading}
              campaign={campaign}
              onClose={() => setReading(null)}
              onEdited={noteChainChanged}
              onJump={setReading}
              onFocus={setFocus}
            />
          </Panel>

          <Separator className="mx-1.5 w-1.5 rounded-md bg-overlay transition-colors hover:bg-ink-faint" />

          <Panel defaultSize="34%" minSize="22%">
            <ChatPane
              key={`${book}:${campaign ?? 'canon'}`}
              book={book}
              campaign={campaign}
              onChainChanged={noteChainChanged}
              focus={focus}
              onClearFocus={() => setFocus(null)}
              raised={raised}
              onRaisedHandled={() => setRaised(null)}
              suggestion={here?.examples.ask ?? ''}
              model={model}
              depth={depth}
              sessionId={session}
              onSpend={spend}
            />
          </Panel>
        </Group>
      </div>

      <Setup
        open={setupOpen}
        onClose={() => setSetupOpen(false)}
        campaigns={campaigns}
        campaign={campaign}
        onCampaign={setCampaign}
        books={config.books}
        book={book}
        onBook={setBook}
        models={config.models}
        model={model}
        onModel={setModel}
        depth={depth}
        onDepth={setDepth}
        debug={debug}
      />

    </TooltipProvider>
  )
}
