'use client'

import type { Cost, RetrievalReport, Usage } from '@/lib/api'
import { Explain } from './ui'

/**
 * What a call cost and what retrieval did. Labels are terse, each with its
 * reason on hover.
 */

export function CallMeter({ usage, cost }: { usage: Usage; cost: Cost }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-meta text-ink-dim">
      <span className="tabular-nums">
        {usage.input.toLocaleString()} in / {usage.output.toLocaleString()} out
      </span>
      <span className="tabular-nums">{money(cost)}</span>
      {age(cost) && (
        <Explain text="Every rate is a claim about the outside world this repository cannot check. An unverified one is arithmetic on a number nobody has confirmed — correct it in backend/core/pricing.yaml and set last_verified.">
          <span className={cost.verified ? '' : 'text-ink-dim'}>{age(cost)}</span>
        </Explain>
      )}
    </div>
  )
}

/**
 * The one line of a retrieval report that is trust, not mechanism: an answer
 * that retrieved nothing is ungrounded, so this survives the debug flip.
 */
export function MissReason({ report }: { report: RetrievalReport | null }) {
  if (!report?.miss_reason) return null
  return (
    <p className="mt-2 text-meta text-ink-dim">{report.miss_reason}</p>
  )
}


export function RetrievalPanel({ report }: { report: RetrievalReport | null }) {
  if (!report) return null

  const byText = report.path === 'text'
  const byMeaning = report.path === 'fused'
  const byName = report.passages_by_path?.graph ?? 0
  const byKeyword = report.passages_by_path?.text ?? 0

  return (
    <div className="mt-2 rounded-md border border-line bg-surface/40 p-3 text-meta">
      <div className="mb-2 flex items-baseline justify-between">
        <span className="text-label font-medium uppercase tracking-wider text-ink-dim">
          Retrieval
        </span>
        <Explain
          text={
            byMeaning
              ? 'Nothing in the question named a rule, so the sections were ranked by meaning and by shared words together. They are the closest matches, not a name the book links.'
              : byText
              ? 'Nothing in the question resolved to a canon entity, so the sections were chosen by a full-text score. They share words with the question and may be about something else.'
              : report.path
                ? 'A name in the question resolved through the alias graph, so these sections are ones the book itself links to that entity.'
                : 'Retrieval returned nothing at all.'
          }
        >
          <span className={byText ? 'text-ink-dim' : report.path ? 'text-ink' : 'text-ink-dim'}>
            {byMeaning ? 'meaning and words' : byText ? 'keyword match' : report.path ? 'by name' : 'nothing'}
          </span>
        </Explain>
      </div>

      {report.anchors.length > 0 && (
        <p className="text-ink-dim">{report.anchors.join(', ')}</p>
      )}
      {byText && report.terms.length > 0 && (
        <p className="text-ink-dim">searched: {report.terms.join(', ')}</p>
      )}
      {report.loose && (
        <p className="text-ink-dim">
          <Explain text="Nothing matched under the scan's own casing rule, so a case-folded pass was used. Weaker evidence than an exact match, which is why it is shown at all.">
            matched with relaxed capitalisation
          </Explain>
        </p>
      )}
      {report.carried && (
        <p className="text-ink-dim">
          <Explain text="This question resolved no name of its own, so it was anchored on what the conversation was already about. A question that names something is never overridden this way.">
            carried from the conversation
          </Explain>
        </p>
      )}

      <p className="mt-1 text-ink-dim">
        {report.passages} passage{report.passages === 1 ? '' : 's'}
        {byName > 0 && byKeyword > 0 && ` (${byName} by name, ${byKeyword} by keyword)`}
        {report.dropped > 0 && `, ${report.dropped} cut by the budget`}
      </p>
      <p className="text-ink-dim">
        <Explain text="Derived relationships come from the book's own structure and are reliable. Guessed ones come from an extractor and roughly a third are wrong — treat each as a lead to check, never as fact.">
          {report.accepted_edges} derived · {report.proposed_edges} guessed
        </Explain>
        {report.proposed_withheld && ' (withheld)'}
      </p>
      {report.miss_reason && (
        <p className="mt-1 text-ink-dim">{report.miss_reason}</p>
      )}
    </div>
  )
}

function money(cost: Cost): string {
  if (cost.unpriced || cost.usd === null) return 'no rate on file'
  return `$${cost.usd.toFixed(5)} est.`
}

function age(cost: Cost): string {
  if (cost.unpriced) return ''
  return cost.last_verified ? `rate of ${cost.last_verified}` : 'rate unverified'
}

export interface Running {
  calls: number
  input: number
  output: number
  usd: number
  /** True once any counted call used a rate nobody has confirmed. */
  unverified: boolean
}

/** The session total: the number that answers "what did this afternoon cost". */
export function SessionMeter({
  running,
  onReset,
}: {
  running: Running
  onReset: () => void
}) {
  return (
    <div className="rounded-md border border-line bg-surface/40">
      <div className="flex items-baseline justify-between border-b border-line px-3 py-2">
        <span className="text-label font-medium uppercase tracking-wider text-ink-dim">
          This session
        </span>
        <button
          onClick={onReset}
          className="text-meta text-ink-faint underline hover:text-ink-dim"
        >
          reset
        </button>
      </div>
      <dl className="grid grid-cols-2 gap-y-1 p-3 text-ui tabular-nums">
        <dt className="text-ink-dim">calls</dt>
        <dd className="text-right text-ink-dim">{running.calls}</dd>
        <dt className="text-ink-dim">input</dt>
        <dd className="text-right text-ink-dim">{running.input.toLocaleString()}</dd>
        <dt className="text-ink-dim">output</dt>
        <dd className="text-right text-ink-dim">{running.output.toLocaleString()}</dd>
        <dt className="text-ink-dim">estimated</dt>
        <dd className="text-right text-ink-dim">${running.usd.toFixed(4)}</dd>
      </dl>
      {/* A total built partly from unchecked rates has to say so. */}
      {running.unverified && running.calls > 0 && (
        <p className="border-t border-line px-3 py-2 text-meta text-ink-dim">
          Includes rates nobody has verified.
        </p>
      )}
    </div>
  )
}


/**
 * The session total, as one header chip; the breakdown is bench data. The
 * unverified mark stays on the chip: an unchecked number is a guess.
 */
export function SpendChip({
  running,
  onReset,
  debug,
}: {
  running: Running
  onReset: () => void
  debug: boolean
}) {
  return (
    <span className="flex items-baseline gap-2 text-meta tabular-nums text-ink-dim">
      <span>
        ${running.usd.toFixed(4)}
        {running.unverified && (
          <Explain text="Some of this used a rate nobody has verified. Correct backend/core/pricing.yaml and set last_verified.">
            <span className="ml-1 text-ink-dim">⚠</span>
          </Explain>
        )}
      </span>
      {debug && (
        <span className="text-ink-faint">
          {running.calls} calls · {running.input.toLocaleString()} in ·{' '}
          {running.output.toLocaleString()} out
        </span>
      )}
      {running.calls > 0 && (
        <button
          onClick={onReset}
          className="text-ink-faint underline hover:text-ink-dim"
        >
          reset
        </button>
      )}
    </span>
  )
}
