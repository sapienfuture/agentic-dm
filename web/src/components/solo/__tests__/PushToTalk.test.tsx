// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { SoloEvent } from '@/lib/solo'
import * as speech from '@/lib/speech'
import { SoloChat } from '../SoloChat'

vi.mock('@/lib/speech', async (original) => ({
  ...(await original<typeof import('@/lib/speech')>()),
  speechEngine: vi.fn(),
  warmSpeech: vi.fn(),
  transcribeClip: vi.fn(),
  startRecording: vi.fn(),
}))

const mocked = vi.mocked(speech)
const props = {
  labels: {}, busy: false, campaign: 'tess', onAccept: vi.fn(), onReject: vi.fn(),
}
const events: SoloEvent[] = []
const box = () => screen.getByLabelText('Your move') as HTMLTextAreaElement
const mic = () => screen.getByRole('button', { name: 'Hold to speak' })

/** A mic whose stop() hands back one second of silence. */
function fakeMic() {
  const stop = vi.fn(async () => new Float32Array(16000))
  mocked.startRecording.mockResolvedValue({ stop })
  return stop
}

beforeEach(() => {
  mocked.speechEngine.mockResolvedValue('local')
  mocked.warmSpeech.mockResolvedValue({ ready: true })
  mocked.transcribeClip.mockResolvedValue('I cast magic missile')
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('push-to-talk', () => {
  it('holds to listen, writes on release, and appends to the box without sending', async () => {
    const stop = fakeMic()
    const onSend = vi.fn()
    render(<SoloChat events={events} {...props} onSend={onSend} />)
    await screen.findByRole('button', { name: 'Hold to speak' })
    fireEvent.change(box(), { target: { value: 'First,' } })

    fireEvent.pointerDown(mic())
    await screen.findByText('Listening…')
    expect(stop).not.toHaveBeenCalled()
    fireEvent.pointerUp(mic())
    await waitFor(() => expect(box().value).toBe('First, I cast magic missile'))

    expect(mocked.transcribeClip).toHaveBeenCalledWith('tess', expect.any(Float32Array))
    expect(onSend).not.toHaveBeenCalled()
    expect(screen.queryByText('Writing…')).toBeNull()
  })

  it('shows Writing… while the clip is being turned into words', async () => {
    fakeMic()
    let finish: (words: string) => void = () => {}
    mocked.transcribeClip.mockReturnValue(new Promise((done) => { finish = done }))
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await screen.findByRole('button', { name: 'Hold to speak' })
    fireEvent.pointerDown(mic())
    await screen.findByText('Listening…')
    fireEvent.pointerUp(mic())
    await screen.findByText('Writing…')
    await act(async () => finish('hello'))
    await waitFor(() => expect(box().value).toBe('hello'))
  })

  it('warms the model when the screen opens', async () => {
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await waitFor(() => expect(mocked.warmSpeech).toHaveBeenCalledWith('tess'))
  })

  it('says why when the mic is denied, and typing still works', async () => {
    mocked.startRecording.mockRejectedValue(Object.assign(new Error('no'), { name: 'NotAllowedError' }))
    const onSend = vi.fn()
    render(<SoloChat events={events} {...props} onSend={onSend} />)
    await screen.findByRole('button', { name: 'Hold to speak' })
    fireEvent.pointerDown(mic())
    await screen.findByText(/microphone is blocked/i)
    expect(mocked.transcribeClip).not.toHaveBeenCalled()

    fireEvent.change(box(), { target: { value: 'I open the door' } })
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    expect(onSend).toHaveBeenCalledWith('I open the door')
  })

  it('is hidden when the engine is the fake one', async () => {
    mocked.speechEngine.mockResolvedValue('fake')
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await waitFor(() => expect(mocked.speechEngine).toHaveBeenCalled())
    await act(async () => {})
    expect(screen.queryByRole('button', { name: 'Hold to speak' })).toBeNull()
    expect(mocked.warmSpeech).not.toHaveBeenCalled()
  })

  it('is hidden when the server will not say which engine runs', async () => {
    mocked.speechEngine.mockRejectedValue(new Error('403'))
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await act(async () => {})
    expect(screen.queryByRole('button', { name: 'Hold to speak' })).toBeNull()
  })

  it('listens to Space while the box is not focused, and not while typing', async () => {
    fakeMic()
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await screen.findByRole('button', { name: 'Hold to speak' })

    box().focus()
    fireEvent.keyDown(box(), { code: 'Space' })
    expect(mocked.startRecording).not.toHaveBeenCalled()

    fireEvent.keyDown(document.body, { code: 'Space' })
    await screen.findByText('Listening…')
    fireEvent.keyUp(document.body, { code: 'Space' })
    await waitFor(() => expect(box().value).toBe('I cast magic missile'))
  })

  it('keeps a failed transcription out of the box and says so', async () => {
    fakeMic()
    mocked.transcribeClip.mockRejectedValue(new Error('the WAV must be mono'))
    render(<SoloChat events={events} {...props} onSend={vi.fn()} />)
    await screen.findByRole('button', { name: 'Hold to speak' })
    fireEvent.pointerDown(mic())
    await screen.findByText('Listening…')
    fireEvent.pointerUp(mic())
    await screen.findByText('the WAV must be mono')
    expect(box().value).toBe('')
  })

  it('is not offered while the GM is busy', async () => {
    render(<SoloChat events={events} {...props} busy onSend={vi.fn()} />)
    const button = await screen.findByRole('button', { name: 'Hold to speak' })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })
})
