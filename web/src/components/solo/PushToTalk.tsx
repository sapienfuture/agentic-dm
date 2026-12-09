'use client'

import { useEffect, useRef, useState } from 'react'

import { describeFailure } from '@/lib/api'
import { CHROME } from '@/lib/palette'
import {
  micProblem, speechEngine, startRecording, transcribeClip, warmSpeech, type Recording,
} from '@/lib/speech'

type Phase = 'idle' | 'listening' | 'writing'

/** True while the key press belongs to something the reader is typing into or pressing. */
const typingTarget = (t: EventTarget | null) =>
  t instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(t.tagName)

/**
 * Hold to speak, release to write. The words go into the message box for the reader to fix
 * and send; this never sends. It shows only when the server runs the local speech engine,
 * warms the model when the screen opens, and a blocked mic only explains itself: typing
 * keeps working.
 */
export function PushToTalk({
  campaign,
  disabled = false,
  onText,
}: {
  campaign: string
  disabled?: boolean
  /** The transcribed words, to be added to the box. */
  onText: (text: string) => void
}) {
  const [local, setLocal] = useState(false)
  const [phase, setPhase] = useState<Phase>('idle')
  const [problem, setProblem] = useState('')
  const recording = useRef<Recording | null>(null)
  // Set on press, cleared on release: a release that lands while the mic is still opening.
  const held = useRef(false)

  useEffect(() => {
    let alive = true
    speechEngine(campaign)
      .then((engine) => {
        if (!alive || engine !== 'local') return
        setLocal(true)
        warmSpeech(campaign).catch(() => {}) // the first press still works if this fails
      })
      .catch(() => {}) // no engine answer means no button; the box is untouched
    return () => { alive = false }
  }, [campaign])

  const press = async () => {
    if (disabled || held.current || phase !== 'idle') return
    held.current = true
    setProblem('')
    setPhase('listening')
    try {
      recording.current = await startRecording()
    } catch (error) {
      held.current = false
      setPhase('idle')
      setProblem(micProblem(error))
      return
    }
    if (!held.current) await release() // let go before the mic opened
  }

  const release = async () => {
    const open = recording.current
    held.current = false
    if (!open) return
    recording.current = null
    setPhase('writing')
    try {
      const words = (await transcribeClip(campaign, await open.stop())).trim()
      if (words) onText(words)
      else setProblem('Nothing was heard. Hold the button and try again.')
    } catch (error) {
      setProblem(describeFailure(error))
    } finally {
      setPhase('idle')
    }
  }

  // Space does the same while the reader is not typing in the box.
  useEffect(() => {
    if (!local) return
    const down = (e: KeyboardEvent) => {
      if (e.code !== 'Space' || e.repeat || typingTarget(e.target)) return
      e.preventDefault()
      void press()
    }
    const up = (e: KeyboardEvent) => {
      if (e.code !== 'Space' || typingTarget(e.target)) return
      void release()
    }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up) }
  })

  if (!local) return null
  const label = phase === 'listening' ? 'Listening…' : phase === 'writing' ? 'Writing…' : 'Hold to speak'
  return (
    <div className="flex flex-col items-stretch gap-1">
      <button type="button" aria-label="Hold to speak" aria-pressed={phase === 'listening'}
        disabled={disabled || phase === 'writing'}
        onPointerDown={() => void press()} onPointerUp={() => void release()}
        onPointerLeave={() => { if (held.current) void release() }}
        onPointerCancel={() => { if (held.current) void release() }}
        className={`${phase === 'listening' ? CHROME.selected : CHROME.row} min-h-11 touch-none select-none rounded-md border border-line px-3 text-ui text-ink-dim`}>
        {label}
      </button>
      {problem && <p aria-live="polite" className="max-w-56 text-meta">{problem}</p>}
    </div>
  )
}
