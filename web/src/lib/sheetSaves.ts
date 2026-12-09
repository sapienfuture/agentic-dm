import { useCallback, useEffect, useRef, useState } from 'react'

type Fields = Record<string, unknown>

type Options<V extends Fields> = {
  /** Reads the saved values from the server. */
  read: () => Promise<V>
  /** Writes the given fields to the server. */
  write: (fields: Fields) => Promise<unknown>
  /** Told about any failed read or write. */
  onError: (error: unknown) => void
}

/**
 * Values that can be edited faster than the server answers. An edit shows at
 * once (merged onto the newest local values), writes go to the server one at a
 * time in the order made, and the server is read again only when no write is
 * pending, so a read never paints over an edit still on its way. After a
 * failed write the values end as the server holds them.
 */
export function useSheetSaves<V extends Fields>({ read, write, onError }: Options<V>) {
  const [values, setValues] = useState<V>({} as V)
  const latest = useRef({ read, write, onError })
  useEffect(() => { latest.current = { read, write, onError } })
  const pending = useRef(0)
  const edits = useRef(0)
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  /** Read the server; the answer is dropped if an edit was made since it was asked for. */
  const load = useCallback(async () => {
    const seen = edits.current
    const fresh = await latest.current.read()
    if (seen === edits.current && pending.current === 0) setValues(fresh)
  }, [])

  const edit = useCallback((fields: Fields) => {
    edits.current += 1
    pending.current += 1
    setValues((old) => ({ ...old, ...fields }))
    const done = queue.current.then(() => latest.current.write(fields)).then(
      () => undefined,
      (e) => latest.current.onError(e),
    ).then(() => {
      pending.current -= 1
      // Not returned: a slow re-read must never hold the next write back.
      if (pending.current === 0) void load().catch((e) => latest.current.onError(e))
    })
    queue.current = done
    return done
  }, [load])

  return { values, load, edit }
}
