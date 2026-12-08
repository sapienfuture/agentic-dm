/**
 * A timestamp, said the way somebody at the table would say it.
 *
 * It feeds the "last changed by X · <when>" line (spec §4), which must read
 * as a sentence, not a raw ISO stamp. No date library: `Date` and `Intl`
 * suffice.
 */
export function humanizeWhen(iso: string, now: Date = new Date()): string {
  const then = new Date(iso)
  if (Number.isNaN(then.getTime())) return iso

  // Clock skew clamps to "just now" rather than going negative.
  const seconds = Math.max(0, Math.round((now.getTime() - then.getTime()) / 1000))
  if (seconds < 60) return 'just now'

  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`

  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`

  const days = Math.round(hours / 24)
  if (days < 7) return `${days} day${days === 1 ? '' : 's'} ago`

  // Beyond a week, a plain local date; the exact instant is in the caller's
  // `title`.
  return then.toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric',
  })
}
