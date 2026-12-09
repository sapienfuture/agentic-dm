/**
 * Push-to-talk's browser half: record the mic as 16 kHz mono 16-bit audio, wrap it as a
 * WAV, and send it to the Mac that runs the game. The server's local speech engine takes
 * only that format, so the browser makes it here rather than the server decoding WebM or
 * MP4. Audio goes to this computer's own backend and is never stored.
 */
import { getJSON, postBytes, postTo } from '@/lib/api'

/** The one format the engine accepts. */
export const SAMPLE_RATE = 16000
/** The server's cap is 2 MB, a little over 60 seconds at this rate. */
export const MAX_SECONDS = 60

/** A WAV file: a 44-byte header, then the samples as little-endian 16-bit PCM. */
export function encodeWav(samples: Float32Array, rate: number = SAMPLE_RATE): Uint8Array {
  const bytes = samples.length * 2
  const out = new Uint8Array(44 + bytes)
  const view = new DataView(out.buffer)
  const text = (at: number, word: string) => {
    for (let i = 0; i < word.length; i++) view.setUint8(at + i, word.charCodeAt(i))
  }
  text(0, 'RIFF'); view.setUint32(4, 36 + bytes, true); text(8, 'WAVE')
  text(12, 'fmt '); view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // plain PCM
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, rate, true)
  view.setUint32(28, rate * 2, true) // bytes per second
  view.setUint16(32, 2, true) // bytes per sample frame
  view.setUint16(34, 16, true) // bits per sample
  text(36, 'data'); view.setUint32(40, bytes, true)
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(44 + i * 2, s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff), true)
  }
  return out
}

/** Linear resampling, for a browser that ignores the 16 kHz it was asked for. */
export function resample(samples: Float32Array, from: number, to: number = SAMPLE_RATE): Float32Array {
  if (from === to) return samples
  const length = Math.floor((samples.length * to) / from)
  const out = new Float32Array(length)
  const step = from / to
  for (let i = 0; i < length; i++) {
    const at = i * step
    const lo = Math.floor(at)
    const hi = Math.min(lo + 1, samples.length - 1)
    out[i] = samples[lo] + (samples[hi] - samples[lo]) * (at - lo)
  }
  return out
}

export interface Recording {
  /** Stop listening and give back the whole clip at 16 kHz. */
  stop: () => Promise<Float32Array>
}

/** Why the mic could not open, in words for the reader; typing is unaffected. */
export function micProblem(error: unknown): string {
  const name = error instanceof Error ? error.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'The microphone is blocked. Allow it in the browser\'s site settings to dictate; typing still works.'
  }
  if (name === 'NotFoundError') return 'No microphone was found. Typing still works.'
  return 'The microphone could not start. Typing still works.'
}

/** Open the mic and start collecting. Rejects with the browser's own error (see micProblem). */
export async function startRecording(): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
  })
  let context: AudioContext
  try {
    context = new AudioContext({ sampleRate: SAMPLE_RATE })
  } catch {
    context = new AudioContext()
  }
  const source = context.createMediaStreamSource(stream)
  // A script processor is the one capture path every browser has without a separate file.
  const tap = context.createScriptProcessor(4096, 1, 1)
  const chunks: Float32Array[] = []
  let seen = 0
  const limit = MAX_SECONDS * context.sampleRate
  tap.onaudioprocess = (event) => {
    if (seen >= limit) return
    chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)))
    seen += event.inputBuffer.length
  }
  source.connect(tap)
  tap.connect(context.destination)
  return {
    stop: async () => {
      tap.disconnect(); source.disconnect()
      stream.getTracks().forEach((t) => t.stop())
      const rate = context.sampleRate
      await context.close()
      const all = new Float32Array(chunks.reduce((n, c) => n + c.length, 0))
      let at = 0
      for (const c of chunks) { all.set(c, at); at += c.length }
      return resample(all, rate)
    },
  }
}

const scope = (campaign: string) => `campaign=${encodeURIComponent(campaign)}`

/** Which speech engine the server runs; the button shows only for `local`. */
export const speechEngine = (campaign: string) =>
  getJSON<{ engine: string }>(`/solo/speech?${scope(campaign)}`).then((r) => r.engine)

/** Load the model now, so the first press does not wait for it. */
export const warmSpeech = (campaign: string) =>
  postTo<{ ready: boolean }>(`/solo/speech/warm?${scope(campaign)}`, {})

/** The words in one recording. */
export const transcribeClip = (campaign: string, samples: Float32Array) =>
  postBytes<{ text: string }>(`/solo/speech?${scope(campaign)}`, encodeWav(samples), 'audio/wav')
    .then((r) => r.text)
