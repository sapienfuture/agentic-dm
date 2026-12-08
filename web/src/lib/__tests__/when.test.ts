/**
 * A raw ISO timestamp, said the way a person at the table would say it, so the
 * "last changed by" line stays readable.
 */
import { describe, expect, it } from 'vitest'

import { humanizeWhen } from '@/lib/when'

const NOW = new Date('2026-09-10T16:00:00.000Z')

describe('humanizeWhen', () => {
  it('never returns the raw ISO string for a recent, valid timestamp', () => {
    const said = humanizeWhen('2026-09-10T15:58:29.732743+00:00', NOW)
    expect(said).not.toContain('T')
    expect(said).not.toContain('+00:00')
  })

  it('says "just now" for anything under a minute old', () => {
    expect(humanizeWhen('2026-09-10T15:59:31.000Z', NOW)).toBe('just now')
  })

  it('says minutes for the next hour', () => {
    expect(humanizeWhen('2026-09-10T15:55:00.000Z', NOW)).toBe('5 minutes ago')
    expect(humanizeWhen('2026-09-10T15:59:00.000Z', NOW)).toBe('1 minute ago')
  })

  it('says hours for the next day', () => {
    expect(humanizeWhen('2026-09-10T13:00:00.000Z', NOW)).toBe('3 hours ago')
    expect(humanizeWhen('2026-09-10T15:00:00.000Z', NOW)).toBe('1 hour ago')
  })

  it('says days out to a week', () => {
    expect(humanizeWhen('2026-09-08T16:00:00.000Z', NOW)).toBe('2 days ago')
  })

  it('falls back to a plain local date beyond a week', () => {
    const said = humanizeWhen('2026-08-01T16:00:00.000Z', NOW)
    expect(said).toContain('2026')
    expect(said).not.toMatch(/ago$/)
  })

  it('clamps a clock-skewed future timestamp to "just now" rather than going negative', () => {
    expect(humanizeWhen('2026-09-10T16:00:05.000Z', NOW)).toBe('just now')
  })

  it('returns the original string for something that does not parse as a date', () => {
    expect(humanizeWhen('not-a-date', NOW)).toBe('not-a-date')
  })
})
