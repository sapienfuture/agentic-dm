// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import Home from '../page'
import Settings from '../c/[campaign]/settings/page'

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }), useParams: () => ({ campaign: 'vale' }) }))
vi.mock('@/components/product/Shell', () => ({ Shell: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }))

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

it('sends the selected system key and shows its name in Setup', async () => {
  const systems = [{ key: 'a', name: 'First' }, { key: 'b', name: 'Second' }]
  const post = vi.fn()
  vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
    if (init.method === 'POST') post(JSON.parse(String(init.body)))
    return Response.json({ campaigns: [], books: [], seats: [], systems, slug: 'vale',
      name: 'Vale', system: url.includes('/settings') ? 'b' : 'a' })
  })
  const home = render(<Home />)
  fireEvent.click(await screen.findByText('Start a table'))
  fireEvent.change(screen.getByPlaceholderText('what do you call it?'), { target: { value: 'Vale' } })
  await screen.findByText('Second')
  fireEvent.change(screen.getByLabelText('Game system'), { target: { value: 'b' } })
  fireEvent.click(screen.getByText('make it'))
  await waitFor(() => expect(post).toHaveBeenCalledWith({ campaign: 'vale', name: 'Vale', book: '', system: 'b' }))
  home.unmount()
  render(<Settings />)
  await screen.findByText(/Game system.*Second/)
})

it('loads system options after signing in without a reload', async () => {
  let signedIn = false
  vi.stubGlobal('fetch', async () => signedIn
    ? Response.json({ campaigns: [], books: [], systems: [{ key: 'a', name: 'First' }] })
    : new Response(null, { status: 401 }))
  render(<Home />)
  const token = await screen.findByPlaceholderText('reader token')
  signedIn = true
  fireEvent.change(token, { target: { value: 'example' } })
  fireEvent.submit(token.closest('form')!)
  fireEvent.click(await screen.findByText('Start a table'))
  await screen.findByText('First')
})
