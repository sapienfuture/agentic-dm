'use client'

import { useState } from 'react'
import { auth } from '@/lib/api'

/**
 * The login wall. The graph holds published books' prose, so each confirmed
 * owner gets a revocable token of their own; `backend/api/auth.py` enforces it.
 * It says what it is, to a friend at the table, not just "password".
 */
export function Door({ onOpened }: { onOpened: () => void }) {
  const [token, setToken] = useState('')
  const [checking, setChecking] = useState(false)
  const [failed, setFailed] = useState<'' | 'refused' | 'unreachable'>('')

  async function tryIt(event: React.FormEvent) {
    event.preventDefault()
    if (!token.trim() || checking) return
    setChecking(true)
    setFailed('')
    auth.set(token)
    // Asked of the API: a gate the client decides is no gate.
    const answer = await auth.check()
    setChecking(false)
    if (answer === 'ok') {
      onOpened()
      return
    }
    // The token is only cleared on a refusal, never because the API was down.
    if (answer === 'refused') auth.clear()
    setFailed(answer)
  }

  return (
    <div className="flex h-full items-center justify-center p-8">
      <form onSubmit={tryIt} className="w-full max-w-sm">
        <h1 className="text-body font-medium text-ink">Your table</h1>
        <p className="mt-2 text-ui leading-relaxed text-ink-dim">
          This reads from the text of <em>Curse of Strahd</em> and{' '}
          <em>Keys from the Golden Vault</em>, so it is shared only with people
          who own them. Ask the DM for a reader token.
        </p>

        <input
          type="password"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          placeholder="reader token"
          autoFocus
          autoComplete="current-password"
          spellCheck={false}
          className="mt-6 w-full rounded-md border border-line bg-surface px-3 py-2 font-mono text-ui text-ink placeholder:text-ink-faint focus:border-line "
        />

        <button
          type="submit"
          disabled={!token.trim() || checking}
          className="mt-3 w-full rounded-md bg-overlay px-3 py-2 text-ui text-ink hover:bg-overlay disabled:cursor-not-allowed disabled:opacity-40"
        >
          {checking ? 'checking…' : 'Open'}
        </button>

        {failed === 'refused' && (
          <p className="mt-3 text-ui text-ink-dim">
            That token was refused. If it used to work, it may have been
            revoked &mdash; ask the DM for a new one.
          </p>
        )}

        {/* Not a refusal, and it says so; the token is kept, so retry costs nothing. */}
        {failed === 'unreachable' && (
          <p className="mt-3 text-ui text-ink-dim">
            Could not reach the API to check. It may be starting up &mdash; your
            token has been kept, so try again in a moment.
          </p>
        )}
      </form>
    </div>
  )
}
