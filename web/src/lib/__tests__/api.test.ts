/**
 * `describeFailure`: a dropped connection (a `TypeError`) must not surface
 * "TypeError: Failed to fetch", while a server refusal keeps its message.
 */
import { describe, expect, it } from 'vitest'

import { describeFailure } from '@/lib/api'

describe('describeFailure', () => {
  it('prints the message of a plain Error -- the shape every thrown, on-purpose failure takes', () => {
    expect(describeFailure(new Error('hb:p13-home:kira already exists in this campaign.')))
      .toBe('hb:p13-home:kira already exists in this campaign.')
  })

  it('does not print a TypeError verbatim -- fetch throws this when it never reached the server', () => {
    const message = describeFailure(new TypeError('Failed to fetch'))
    expect(message).not.toContain('TypeError')
    expect(message).not.toContain('Failed to fetch')
  })

  it('does not print any other native error type verbatim either', () => {
    // Covers any non-`Error` a browser's fetch throws (Safari, Firefox, ...).
    expect(describeFailure(new RangeError('boom'))).not.toContain('RangeError')
  })

  it('gives something a reader can act on for whatever is not an Error at all', () => {
    expect(describeFailure('a plain string')).not.toBe('a plain string')
    expect(describeFailure(undefined).length).toBeGreaterThan(0)
  })
})
