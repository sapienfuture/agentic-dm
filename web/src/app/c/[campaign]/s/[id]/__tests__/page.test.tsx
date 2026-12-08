// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// Movable: the popout pushes to another section on this route.
let onSection = 'kftgv:the-thing'

vi.mock('next/navigation', () => ({
  useParams: () => ({ campaign: 'p1', id: onSection }),
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/lib/api', async (orig) => {
  const real = await orig<typeof import('@/lib/api')>()
  return {
    ...real,
    tableAPI: {
      ...real.tableAPI,
      // An unidentified reader runs the table (`useRuns`), so the rail is offered.
      whoami: vi.fn().mockResolvedValue({ reader: '', role: '', identified: false }),
      revealed: vi.fn().mockResolvedValue({ revealed: [] }),
    },
    labAPI: {
      ...real.labAPI,
      config: vi.fn(),
      generate: vi.fn(),
      store: vi.fn(),
      deriveEdges: vi.fn().mockResolvedValue({ written: 0, dropped: {} }),
      section: vi.fn().mockResolvedValue({
        section_id: 'kftgv:the-thing',
        describes: null,
        heading: 'The Thing',
        text: 'Something happens.',
        plane: 'canon',
        kind: null,
        chapter: 'Chapter One',
        from_canon: [],
        from_yours: [],
        from_context: [],
        invented: [],
        edited: null,
        cites: [],
        connections: [],
        mentions: [],
      }),
    },
  }
})

import SectionPage from '@/app/c/[campaign]/s/[id]/page'
import { labAPI } from '@/lib/api'

// Reset call counts too: `config`/`generate` are shared across tests.
beforeEach(() => {
  vi.clearAllMocks()
  onSection = 'kftgv:the-thing'
})

/**
 * Drafting line, draft error and `DraftCard` must each be guarded by mode,
 * not by `!kept` alone.
 */
describe('SectionPage draft/write mode isolation', () => {
  it('shows drafting only while draft mode is open, and clears it on switching to write', async () => {
    let resolveConfig!: (v: unknown) => void
    const configPromise = new Promise((resolve) => {
      resolveConfig = resolve
    })
    vi.mocked(labAPI.config).mockReturnValue(configPromise as never)

    render(<SectionPage />)

    const draftButton = await screen.findByText('draft it for me')
    fireEvent.click(draftButton)

    // (a) drafting shows only while the draft mode is open.
    await screen.findByText('drafting…')

    const writeButton = screen.getByText('write a scene here')
    fireEvent.click(writeButton)

    // (b) switching to write mid-flight hides the drafting line.
    await screen.findByPlaceholderText('your words')
    expect(screen.queryByText('drafting…')).toBeNull()

    // Let the in-flight request settle so it does not leak into the next test.
    resolveConfig({ default_model: 'm', defaults: {}, books: [] })
  })

  it('shows a failed draft error at rest, and clears it when write opens next', async () => {
    vi.mocked(labAPI.config).mockRejectedValue(new Error('Error: the model refused'))

    render(<SectionPage />)

    const draftButton = await screen.findByText('draft it for me')
    fireEvent.click(draftButton)

    // (c) a failed draft shows its error with the rail back at rest.
    await waitFor(() => expect(screen.getByText(/the model refused/)).toBeDefined())
    expect(screen.getByText('draft it for me').getAttribute('aria-pressed')).toBe('false')
    expect(screen.getByText('write a scene here').getAttribute('aria-pressed')).toBe('false')

    // (d) opening write after a failure shows no stale error.
    fireEvent.click(screen.getByText('write a scene here'))
    await screen.findByPlaceholderText('your words')
    expect(screen.queryByText(/the model refused/)).toBeNull()
  })

  // Guards against a self-cancelling request: if `drafting` became an effect
  // dependency, a failure with no mode switch would be swallowed.
  it('still shows the error after a real delay, with no mode switch at all', async () => {
    let rejectConfig!: (e: unknown) => void
    const configPromise = new Promise((_resolve, reject) => {
      rejectConfig = reject
    })
    configPromise.catch(() => undefined)
    vi.mocked(labAPI.config).mockReturnValue(configPromise as never)

    render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))
    await screen.findByText('drafting…')

    // Several real ticks with the DM doing nothing else.
    await new Promise((resolve) => setTimeout(resolve, 0))
    await new Promise((resolve) => setTimeout(resolve, 0))
    await new Promise((resolve) => setTimeout(resolve, 0))

    rejectConfig(new Error('Error: the model refused, eventually'))
    await waitFor(() =>
      expect(screen.queryByText(/the model refused, eventually/)).not.toBeNull(),
    )
  })
})

/** A late failure must not unmount `WriteBlock` and lose the DM's typed words. */
describe('a draft failure that lands after the DM has moved on', () => {
  it('does not unmount WriteBlock or lose what was typed into it', async () => {
    let rejectConfig!: (e: unknown) => void
    const configPromise = new Promise((_resolve, reject) => {
      rejectConfig = reject
    })
    // Swallow the rejection so vitest's unhandled-rejection guard stays quiet.
    configPromise.catch(() => undefined)
    vi.mocked(labAPI.config).mockReturnValue(configPromise as never)

    render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))
    await screen.findByText('drafting…')

    // The DM gives up waiting and starts writing their own scene instead.
    fireEvent.click(screen.getByText('write a scene here'))
    const body = await screen.findByPlaceholderText('your words')
    fireEvent.change(body, { target: { value: 'the words the DM already typed' } })

    // The abandoned draft request now fails.
    rejectConfig(new Error('Error: the model refused'))
    await new Promise((resolve) => setTimeout(resolve, 0))

    // The write form survives with the DM's words, and no stale error.
    expect(screen.getByPlaceholderText('your words')).toHaveProperty(
      'value',
      'the words the DM already typed',
    )
    expect(screen.queryByText(/the model refused/)).toBeNull()
  })

  it('still issues a fresh request the next time draft mode opens', async () => {
    // Two independent promises: proves `drafting` was not left stuck `true`.
    const rejectors: Array<(e: unknown) => void> = []
    vi.mocked(labAPI.config).mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectors.push(reject)
        }) as never,
    )

    render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))
    await screen.findByText('drafting…')
    expect(labAPI.config).toHaveBeenCalledTimes(1)

    // Abandon it for write, then let the first request fail once abandoned.
    fireEvent.click(screen.getByText('write a scene here'))
    await screen.findByPlaceholderText('your words')
    rejectors[0](new Error('Error: the model refused'))
    await new Promise((resolve) => setTimeout(resolve, 0))

    // A fresh request goes out only if `.finally` reset `drafting`.
    fireEvent.click(screen.getByText('draft it for me'))
    await waitFor(() => expect(labAPI.config).toHaveBeenCalledTimes(2))
  })
})

/**
 * A failed draft must not re-fire itself: one request per click. Fails with
 * extra calls if a `drafting` dependency loop returns.
 */
describe('a draft failure does not retry itself against the backend', () => {
  it('issues exactly one request per click, even after that request fails', async () => {
    const rejectors: Array<(e: unknown) => void> = []
    vi.mocked(labAPI.config).mockImplementation(
      () =>
        new Promise((_resolve, reject) => {
          rejectors.push(reject)
        }) as never,
    )

    render(<SectionPage />)
    fireEvent.click(await screen.findByText('draft it for me'))
    await screen.findByText('drafting…')
    expect(labAPI.config).toHaveBeenCalledTimes(1)

    // Fail it, without the DM ever leaving draft mode or clicking anything.
    rejectors[0](new Error('Error: backend said no'))
    await waitFor(() => expect(screen.getByText(/backend said no/)).toBeDefined())

    // Give any hidden retry every chance to fire.
    for (let i = 0; i < 10; i++) {
      await new Promise((resolve) => setTimeout(resolve, 0))
    }
    expect(labAPI.config).toHaveBeenCalledTimes(1)
  })
})

/**
 * The stored block must show the DM's edited words under ✎ YOURS, not the
 * model's original prose.
 */
describe('storing an edited draft', () => {
  it('shows the DM\'s edited words in the stored block, not the model\'s', async () => {
    vi.mocked(labAPI.config).mockResolvedValue({
      default_model: 'm',
      defaults: {},
      books: [{ slug: 'kftgv' }],
    } as never)
    vi.mocked(labAPI.generate).mockResolvedValue({
      kind: 'scene',
      subject: 'The Thing',
      title: 'A quiet scene',
      body: 'the model wrote this',
      from_canon: [],
      from_yours: [],
      from_context: [],
      invented: [],
      sources: [],
      model: 'm',
    } as never)
    vi.mocked(labAPI.store).mockResolvedValue({ section_id: 'p1:kept' } as never)

    render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))

    const editable = await screen.findByDisplayValue('the model wrote this')
    fireEvent.change(editable, { target: { value: "the DM's own rewrite" } })

    fireEvent.click(screen.getByText('store as yours'))

    // The stored block replaces the card, with the words actually stored.
    await waitFor(() => expect(screen.queryByText('store as yours')).toBeNull())
    expect(screen.getByText("the DM's own rewrite")).toBeDefined()
    expect(screen.queryByText('the model wrote this')).toBeNull()
    expect(screen.getAllByText(/✎ YOURS/).length).toBeGreaterThan(0)

    // And what went to the graph is the same text the screen is showing.
    expect(vi.mocked(labAPI.store).mock.calls[0][0]).toMatchObject({
      body: "the DM's own rewrite",
      generated_body: 'the model wrote this',
    })
  })
})

/** Toggling draft off and on mid-flight must ask again, not strand the DM. */
describe('toggling draft off and on again mid-flight', () => {
  it('asks again instead of stranding the DM with nothing at all', async () => {
    // A request that never settles, so the first one is genuinely in flight.
    vi.mocked(labAPI.config).mockImplementation(() => new Promise(() => {}) as never)

    render(<SectionPage />)

    const draftButton = await screen.findByText('draft it for me')
    fireEvent.click(draftButton)
    await screen.findByText('drafting…')
    expect(labAPI.config).toHaveBeenCalledTimes(1)

    // Off -- the DM changes their mind while the first request is still out.
    fireEvent.click(draftButton)
    expect(screen.queryByText('drafting…')).toBeNull()

    // And on again. A request must go out, and the spinner must come back.
    fireEvent.click(draftButton)
    await screen.findByText('drafting…')
    expect(labAPI.config).toHaveBeenCalledTimes(2)
  })
})

/**
/**
 * The DM's material must not follow them to another section: the route
 * reuses the component, and a draft would anchor to the wrong scene.
 */
describe('moving to another section', () => {
  it('leaves the stored block behind with the section it belongs to', async () => {
    vi.mocked(labAPI.config).mockResolvedValue({
      default_model: 'm',
      defaults: {},
      books: [{ slug: 'kftgv' }],
    } as never)
    vi.mocked(labAPI.generate).mockResolvedValue({
      kind: 'scene',
      subject: 'The Thing',
      title: 'A quiet scene',
      body: 'the model wrote this',
      from_canon: [],
      from_yours: [],
      from_context: [],
      invented: [],
      sources: [],
      model: 'm',
    } as never)
    vi.mocked(labAPI.store).mockResolvedValue({ section_id: 'p1:kept' } as never)

    const { rerender } = render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))
    fireEvent.click(await screen.findByText('store as yours'))
    await waitFor(() => expect(screen.getByText('the model wrote this')).toBeDefined())

    // The DM follows a name in the prose to another section.
    onSection = 'kftgv:somewhere-else'
    rerender(<SectionPage />)

    expect(screen.queryByText('the model wrote this')).toBeNull()
  })

  it('lets the rail open again on the same section after a store', async () => {
    vi.mocked(labAPI.config).mockResolvedValue({
      default_model: 'm',
      defaults: {},
      books: [{ slug: 'kftgv' }],
    } as never)
    vi.mocked(labAPI.generate).mockResolvedValue({
      kind: 'scene',
      subject: 'The Thing',
      title: 'A quiet scene',
      body: 'the model wrote this',
      from_canon: [],
      from_yours: [],
      from_context: [],
      invented: [],
      sources: [],
      model: 'm',
    } as never)
    vi.mocked(labAPI.store).mockResolvedValue({ section_id: 'p1:kept' } as never)

    render(<SectionPage />)

    fireEvent.click(await screen.findByText('draft it for me'))
    fireEvent.click(await screen.findByText('store as yours'))
    await waitFor(() => expect(screen.getByText('the model wrote this')).toBeDefined())

    // Storing must not latch the rail shut.
    fireEvent.click(screen.getByText('write a scene here'))
    await screen.findByPlaceholderText('your words')
  })
})
