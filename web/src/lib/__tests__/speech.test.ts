import { describe, expect, it } from 'vitest'

import { encodeWav, micProblem, resample } from '../speech'

const ascii = (b: Uint8Array, from: number, to: number) => String.fromCharCode(...b.slice(from, to))

describe('encodeWav', () => {
  it('writes the exact 44-byte header of a 16 kHz mono 16-bit PCM file', () => {
    const wav = encodeWav(new Float32Array([0, 0.5, -0.5, 1]), 16000)
    const view = new DataView(wav.buffer)
    expect(wav.length).toBe(44 + 8)
    expect(ascii(wav, 0, 4)).toBe('RIFF')
    expect(view.getUint32(4, true)).toBe(36 + 8)
    expect(ascii(wav, 8, 16)).toBe('WAVEfmt ')
    expect(view.getUint32(16, true)).toBe(16)
    expect(view.getUint16(20, true)).toBe(1) // PCM
    expect(view.getUint16(22, true)).toBe(1) // mono
    expect(view.getUint32(24, true)).toBe(16000)
    expect(view.getUint32(28, true)).toBe(32000)
    expect(view.getUint16(32, true)).toBe(2)
    expect(view.getUint16(34, true)).toBe(16)
    expect(ascii(wav, 36, 40)).toBe('data')
    expect(view.getUint32(40, true)).toBe(8)
  })

  it('turns floats into 16-bit samples, clamping what is out of range', () => {
    const wav = encodeWav(new Float32Array([0, 0.5, -0.5, 1, -1, 2, -2]))
    const view = new DataView(wav.buffer)
    const samples = Array.from({ length: 7 }, (_, i) => view.getInt16(44 + i * 2, true))
    expect(samples).toEqual([0, 16384, -16384, 32767, -32768, 32767, -32768])
  })

  it('makes a header-only file for no samples', () => {
    expect(encodeWav(new Float32Array(0)).length).toBe(44)
  })
})

describe('resample', () => {
  it('leaves a 16 kHz clip alone', () => {
    const clip = new Float32Array([0.1, 0.2])
    expect(resample(clip, 16000)).toBe(clip)
  })

  it('brings 48 kHz down to a third of the samples', () => {
    const clip = Float32Array.from({ length: 48 }, (_, i) => i / 48)
    const out = resample(clip, 48000)
    expect(out.length).toBe(16)
    expect(out[0]).toBeCloseTo(0)
    expect(out[1]).toBeCloseTo(3 / 48)
  })
})

describe('micProblem', () => {
  it('explains a blocked mic and says typing still works', () => {
    const denied = Object.assign(new Error('x'), { name: 'NotAllowedError' })
    expect(micProblem(denied)).toMatch(/blocked/)
    expect(micProblem(denied)).toMatch(/typing still works/i)
  })

  it('tells a missing mic from a broken one', () => {
    expect(micProblem(Object.assign(new Error('x'), { name: 'NotFoundError' }))).toMatch(/No microphone/)
    expect(micProblem(new Error('boom'))).toMatch(/could not start/)
  })
})
