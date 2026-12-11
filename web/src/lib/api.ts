/**
 * The lab's view of the FastAPI backend. Every provenance field (retrieval
 * path, withheld guesses, carried anchors, price age) survives deliberately.
 */

/**
 * Where the backend is, derived from the page's own host so the DM on localhost
 * and a player on the LAN both reach it. `NEXT_PUBLIC_API_BASE` wins when set.
 * The server branch is a prerender placeholder; every call runs in the browser.
 */
const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE ??
  (typeof window === 'undefined'
    ? 'http://127.0.0.1:8000/api'
    : `${window.location.protocol}//${window.location.hostname}:8000/api`)

/**
 * The reader token, attached to every request by `send`. The graph holds book
 * prose, so the deployment is gated; `backend/api/auth.py` is the other half.
 */
const TOKEN_KEY = 'agentic-dm.reader-token'

let token = ''
//: Whether `auth.load()` has run. An empty token is a legitimate answer, and
//: re-reading on every request would undo `clear()`.
let loaded = false
let refusedHandler: (() => void) | null = null

const SESSION_KEY = 'agentic-dm.session'

/** This browser's own conversation id, persisted across reloads.
 *  The API keys agents on it, so a shared constant would merge every reader's
 *  history; persisting lets a refresh return to the same conversation. */
export function sessionId(): string {
  if (typeof window === 'undefined') return 'lab'
  let found = window.localStorage.getItem(SESSION_KEY)
  if (!found) {
    found =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
    window.localStorage.setItem(SESSION_KEY, found)
  }
  return found
}

export const auth = {
  /** Read back what this browser was given. Guarded for the server render. */
  load(): string {
    if (typeof window === 'undefined') return ''
    token = window.localStorage.getItem(TOKEN_KEY) ?? ''
    loaded = true
    return token
  },
  set(value: string) {
    token = value.trim()
    loaded = true
    if (typeof window !== 'undefined') window.localStorage.setItem(TOKEN_KEY, token)
  },
  clear() {
    token = ''
    // Still loaded: "no token" is a known answer, and re-reading would undo the clear.
    loaded = true
    if (typeof window !== 'undefined') window.localStorage.removeItem(TOKEN_KEY)
  },
  has(): boolean {
    return token.length > 0
  },
  /** Called when the API refuses us, so the app can show the door again. */
  onRefused(handler: () => void) {
    refusedHandler = handler
  },
  /** Whether the API accepts this token: `refused` only on a 401, so a down
   *  API reads as `unreachable` rather than telling a good token it failed. */
  async check(): Promise<'ok' | 'refused' | 'unreachable'> {
    try {
      const response = await send(`${API_BASE}/lab/config`)
      if (response.ok) return 'ok'
      return response.status === 401 ? 'refused' : 'unreachable'
    } catch {
      // `send` rejects on a network failure.
      return 'unreachable'
    }
  },
}

/**
 * `fetch`, carrying the token. A 401 clears the stored token rather than
 * retrying: the token is wrong or revoked, so ask for a new one.
 */
async function send(url: string, init: RequestInit = {}): Promise<Response> {
  // Loaded lazily here: child effects run before the shell's, and a 401 from
  // an unloaded token would clear the stored one.
  if (!loaded) auth.load()
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(url, { ...init, headers })
  if (response.status === 401) {
    auth.clear()
    refusedHandler?.()
  }
  return response
}

/**
 * A message fit for a player from whatever a failed request threw. Our helpers
 * throw plain `Error` with the server's detail; `fetch` throws `TypeError` on a
 * network failure, whose text is not for readers.
 */
export function describeFailure(error: unknown): string {
  if (error instanceof Error && error.name === 'Error') return error.message
  return "Couldn't reach the table. Check your connection and try again."
}

export interface ModelInfo {
  id: string
  label: string
  note: string
  input_per_1m: number | null
  output_per_1m: number | null
  /** `null` means NOBODY HAS CHECKED this rate, and the UI has to say so. */
  last_verified: string | null
}

export interface Depth {
  passages: number
  max_edges: number
  include_proposed: boolean
  passage_width: 'section' | 'sentence'
}

export interface LabConfig {
  models: ModelInfo[]
  default_model: string
  kinds: string[]
  defaults: Depth
  /** Counted from the graph, never written down. */
  books: BookInfo[]
}

export interface BookInfo {
  slug: string
  title: string
  chapters: number
  /** Starter subjects from the book's seed, keyed `ask`/`quest`/`npc`/`monster`. */
  examples: Record<string, string>
}

export interface Usage {
  input: number
  output: number
  total: number
}

export interface Cost {
  usd: number | null
  model: string
  last_verified: string | null
  verified: boolean
  /** The model is not in the rate table at all: distinct from an old rate. */
  unpriced: boolean
}

export interface Source {
  source: string
  type: string
  chapter: string
  section: string
  /** Per PASSAGE, not per question -- a mixed result is the normal case. */
  path: string
  citation: string
}

export interface RetrievalReport {
  /** How the QUESTION resolved: on a name, or on nothing. */
  path: string
  /** Which path put each passage there. */
  passages_by_path: Record<string, number>
  anchors: string[]
  passages: number
  dropped: number
  accepted_edges: number
  proposed_edges: number
  proposed_withheld: boolean
  loose: boolean
  /** The question resolved nothing; the anchors came from the conversation. */
  carried: boolean
  terms: string[]
  miss_reason: string
}

export interface SubgraphView {
  nodes: {
    id: string
    name: string
    labels: string[]
    how: string
    turn: number
    /** False when no section of the book names this (an extracted node with no
     *  mention to quote); the panel must show it apart from book things. */
    named_by_book?: boolean
  }[]
  edges: {
    source: string
    rel_type: string
    target: string
    status: string
    how: string
    turn: number
  }[]
  /** Pairs of held entities named in one sentence. Reader-only, never sent to
   *  the model (see `lookup.TOGETHER`). */
  together?: { source: string; target: string; sentences: number }[]
  passages: number
  turn: number
}

export interface ChatReply {
  message: string
  sources: Source[]
  usage: Usage
  cost: Cost
  retrieval: RetrievalReport | null
  subgraph: SubgraphView | null
  model: string
  /** Draft cards the model asked for. Never part of `message`, so provenance
   *  stays split. */
  generations?: GeneratedReply[]
}

export interface GeneratedReply {
  kind: string
  subject: string
  title: string
  body: string
  from_canon: { claim: string; cite: string }[]
  from_yours?: { claim: string; cite: string }[]
  /** The section this replaces; storing it rewrites rather than mints. */
  revises?: string
  invented: string[]
  /** What came from the conversation rather than the book or the model. */
  from_context?: string[]
  sources: Source[]
  usage: Usage
  cost: Cost
  retrieval: RetrievalReport | null
  error: string
  raw: string
  model: string
  /** Set on a card the chat agent asked for: the canon section it goes after. */
  anchor?: string
  /** Chapters this generation is about, heaviest first, for the picker. */
  relevant_chapters?: string[]
  carried?: string[]
  /** What the generation says it contains. Absent on a single-artifact card. */
  elements?: ClusterElement[]
  /** Declared but not stored (too often type-impossible); shown and counted. */
  edges?: unknown[]
  /** Manifest entries thrown away, by reason. */
  manifest_dropped?: Record<string, number>
  /** Set on a draft about something that exists; store routes to `/expand`,
   *  which mints nothing. */
  expands?: string
}

export interface SectionRead {
  section_id: string
  /** The entity this section is about, so it is not listed as a connection of
   *  itself. */
  describes: string | null
  heading: string
  text: string
  plane: 'canon' | 'campaign'
  kind: string | null
  chapter: string | null
  from_canon: { claim: string; cite: string }[]
  /** Claims that cite the DM's OWN sections, re-filed off `from_canon`. */
  from_yours: { claim: string; cite: string }[]
  from_context: string[]
  invented: string[]
  edited: boolean | null
  cites: string[]
  /** One hop out from everything this prose names. */
  connections: {
    from: string
    /** Both ends by id, so a guess can be rejected. */
    from_id: string
    rel: string
    to: string
    to_id: string
    plane: 'canon' | 'campaign'
    status: string | null
  }[]
  /** Entities this prose names, from the mention triangle rather than string
   *  matching, so highlights agree with retrieval. */
  mentions: {
    entity_id: string
    name: string
    kind: string | null
    plane: 'canon' | 'campaign'
    surface: string
  }[]
}

export interface EntityRead {
  entity_id: string
  name: string
  kind: string | null
  plane: 'canon' | 'campaign'
  /** Whether any section of the book names this (false for extractor-described
   *  entities). Meaningless on the campaign plane. */
  named_by_book: boolean
  role: string | null
  invented: string[]
  labels: string[]
  own_section: string | null
  named_in: {
    section_id: string
    heading: string
    plane: string
    /** What that section actually says about it, quoted exactly. */
    says: string[]
  }[]
  /** What it is connected to. `status` travels so a guess is never rendered as
   *  a derived fact. */
  connections: {
    dir: 'in' | 'out'
    rel: string
    status: string | null
    other: string
    other_id: string
    other_labels: string[]
    other_plane: 'canon' | 'campaign'
  }[]
}

export interface CampaignElement {
  entity_id: string
  name: string
  kind: string
  role: string | null
  introduced_in: string | null
  /** The section written ABOUT it. Null means it is still only a name. */
  own_section: string | null
}

export interface ClusterElement {
  name: string
  kind: string
  role?: string
  from_canon?: { claim: string; cite: string }[]
  invented?: string[]
}

export interface PlannedElement extends ClusterElement {
  entity_id: string
  collides_with: string
}

export interface ClusterCollision {
  name: string
  kind: string
  canon_id: string
  choices: string[]
}

export interface ClusterPlan {
  campaign: string
  elements: PlannedElement[]
  collisions: ClusterCollision[]
  dropped: Record<string, number>
  /** Type-checked relationships between things this cluster mints. */
  edges: { source: string; target: string; rel_type: string }[]
  /** Reason -> count for the ones dropped, so a card can say why. */
  edges_dropped: Record<string, number>
  /** Relationships written backwards, held in the legal direction. Offered,
   *  never applied. */
  edges_reversible: {
    source: string
    target: string
    rel_type: string
    /** Sent by the server so the client never re-folds it. */
    key: string
  }[]
  storable: boolean
}

export interface CampaignInfo {
  slug: string
  name: string
  books: string[]
  sections: number
}

export interface OrderRow {
  /** What this sits inside, or "". Containment, not order; see
   *  `backend/campaign/ontology.py`. */
  parent: string
  /** chapter | section | subsection | scene | encounter */
  level: string
  section_id: string
  heading: string
  origin: 'canon' | 'campaign'
  skipped: boolean
  /** Its chapter, so a picker can group by adventure. */
  chapter?: string
}

export interface StoredResult {
  entity_id: string
  section_id: string
  citations: number
  chain_changes: number
  anchored_after: string
}

export async function getJSON<T>(path: string): Promise<T> {
  const response = await send(`${API_BASE}${path}`)
  if (!response.ok) throw new Error(`${path} failed: ${response.status}`)
  return response.json()
}

/** Posts to a path OUTSIDE `/lab`, which `post` below prefixes. */
export async function postTo<T>(path: string, body: unknown): Promise<T> {
  const response = await send(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    // A detail may be a list (validation) or an object (collision), not a string.
    throw new Error(readableDetail(body) || `${path} failed: ${response.status}`)
  }
  return response.json()
}

/** Posts raw bytes (a spoken clip) to a path outside `/lab`; the reply is JSON. */
export async function postBytes<T>(path: string, bytes: Uint8Array, type: string): Promise<T> {
  const response = await send(`${API_BASE}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': type },
    body: bytes as BodyInit,
  })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(readableDetail(body) || `${path} failed: ${response.status}`)
  }
  return response.json()
}

function readableDetail(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail
  if (!detail) return ''
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((entry) => (entry as { msg?: string })?.msg ?? JSON.stringify(entry))
      .join('; ')
  }
  const named = detail as { message?: string }
  return named.message ?? JSON.stringify(detail)
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await send(`${API_BASE}/lab${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    // Surface the backend's own message; a 500 usually carries the real reason.
    const detail = await response.text()
    throw new Error(`${response.status}: ${detail}`)
  }
  return response.json()
}

export const labAPI = {
  async config(): Promise<LabConfig> {
    const response = await send(`${API_BASE}/lab/config`)
    if (!response.ok) throw new Error(`config failed: ${response.status}`)
    return response.json()
  },

  chat(
    message: string,
    model: string,
    depth: Depth,
    sessionId: string,
    book: string,
    campaign: string | null,
    /** A section or entity id the DM has open. Biases retrieval; never narrows it. */
    focus = '',
  ) {
    return post<ChatReply>('/chat', {
      message, model, depth, session_id: sessionId, book, campaign,
      focus,
    })
  },

  generate(
    kind: string,
    subject: string,
    model: string,
    depth: Depth,
    book: string,
    campaign: string | null,
    /** The draft being replaced and the one thing to change. Both or neither. */
    revision?: { previous: string; note: string },
  ) {
    return post<GeneratedReply>('/generate', {
      kind,
      subject,
      model,
      depth,
      book,
      campaign,
      previous: revision?.previous ?? '',
      note: revision?.note ?? '',
    })
  },

  campaigns(): Promise<{ campaigns: CampaignInfo[] }> {
    return getJSON('/homebrew/campaigns')
  },

  runningOrder(campaign: string): Promise<{ sections: OrderRow[] }> {
    return getJSON(`/homebrew/running-order?campaign=${encodeURIComponent(campaign)}`)
  },

  /** Approve a card into the graph. The card is the gate; this is the write. */
  store(body: {
    campaign: string
    kind: string
    title: string
    body: string
    generated_body: string
    from_canon: { claim: string; cite: string }[]
    from_yours: { claim: string; cite: string }[]
    invented: string[]
    from_context: string[]
    sources: Source[]
    anchor: string | null
    model: string
  }): Promise<StoredResult> {
    return postTo<StoredResult>('/homebrew/store', body)
  },

  /** What storing WOULD do. Called on every card edit; writes nothing. */
  planCluster(body: Record<string, unknown>): Promise<ClusterPlan> {
    return postTo<ClusterPlan>('/homebrew/plan-cluster', body)
  },

  storeCluster(body: Record<string, unknown>): Promise<StoredResult> {
    return postTo<StoredResult>('/homebrew/store-cluster', body)
  },

  section(sectionId: string, campaign: string | null): Promise<SectionRead> {
    const scope = campaign ? `&campaign=${encodeURIComponent(campaign)}` : ''
    return getJSON(`/homebrew/section?section_id=${encodeURIComponent(sectionId)}${scope}`)
  },

  /** What the graph holds about one thing, for a reader who clicked its name. */
  entity(entityId: string, campaign: string | null): Promise<EntityRead> {
    const scope = campaign ? `&campaign=${encodeURIComponent(campaign)}` : ''
    return getJSON(`/homebrew/entity?entity_id=${encodeURIComponent(entityId)}${scope}`)
  },

  /** Rewrite stored prose. Refuses anything that is not this campaign's,
   *  which includes the book. */
  editSection(campaign: string, sectionId: string, body: string) {
    return postTo<{ section_id: string; edited: boolean; changed: boolean }>(
      '/homebrew/edit',
      { campaign, section_id: sectionId, body },
    )
  },

  /** Propose relationships from a stored section's prose. A model call, so it
   *  runs after a write; results are `proposed`, never mixed with asserted. */
  deriveEdges(campaign: string, sectionId: string) {
    return postTo<{ written: number; dropped: Record<string, number> }>(
      '/homebrew/derive-edges',
      { campaign, section_id: sectionId },
    )
  },

  /** Put a section right after another. Sequence only, not containment. */
  move(campaign: string, sectionId: string, after: string) {
    return postTo<{ changed: number; noop?: string }>('/homebrew/move', {
      campaign,
      section_id: sectionId,
      after,
    })
  },

  /** Put a section inside another, or '' for top level. Containment only. */
  nest(campaign: string, sectionId: string, parent: string) {
    return postTo<{ section_id: string; parent: string }>('/homebrew/nest', {
      campaign,
      section_id: sectionId,
      parent,
    })
  },

  /** Ask a draft what things it contains, after the fact, for when the write
   *  path found none. */
  findElements(
    body: string,
    subject: string,
    kind: string,
    book: string,
    campaign: string | null,
    model: string,
  ) {
    return post<{
      elements: GeneratedReply['elements']
      edges: GeneratedReply['edges']
      dropped: Record<string, number>
    }>('/find-elements', { body, subject, kind, book, campaign, model })
  },

  /** Reject a guess so it stays rejected; deleting lets the next read-back
   *  propose it again. */
  rejectEdge(campaign: string, source: string, relType: string, target: string) {
    return postTo<{ rejected: number; note?: string }>('/homebrew/reject-edge', {
      campaign,
      source,
      rel_type: relType,
      target,
    })
  },

  /** Change the one line a stub is made of. */
  setRole(campaign: string, entityId: string, role: string) {
    return postTo<{ entity_id: string; role: string }>('/homebrew/role', {
      campaign,
      entity_id: entityId,
      role,
    })
  },

  elements(campaign: string): Promise<{ elements: CampaignElement[]; unwritten: number }> {
    return getJSON(`/homebrew/elements?campaign=${encodeURIComponent(campaign)}`)
  },

  draftExpansion(campaign: string, entityId: string): Promise<GeneratedReply> {
    return postTo<GeneratedReply>('/homebrew/draft-expansion', {
      campaign,
      entity_id: entityId,
    })
  },

  expand(body: Record<string, unknown>): Promise<StoredResult> {
    return postTo<StoredResult>('/homebrew/expand', body)
  },

  skip(campaign: string, sectionId: string) {
    return postTo('/homebrew/skip', { campaign, section_id: sectionId })
  },

  unskip(campaign: string, sectionId: string) {
    return postTo('/homebrew/unskip', { campaign, section_id: sectionId })
  },

  reset(sessionId: string) {
    return send(`${API_BASE}/lab/reset?session_id=${encodeURIComponent(sessionId)}`, {
      method: 'POST',
    })
  },
}

/**
 * The table's own API, read by players as well as the DM. Nothing here asks
 * for a view: the server derives the audience from the seat (`_for_player` in
 * `backend/api/routes/table.py`); `preview` can only narrow a DM to the table's.
 */

export interface Seat {
  reader: string
  role: 'dm' | 'player'
}

export interface Whoami {
  reader: string
  role: string
  identified: boolean
}

export interface SessionRow {
  id: string
  number: number
  title: string
  /** DM payload only. */
  status?: string
  held_on: string
  /** DM payload only. */
  planned?: number
  /** DM payload only. */
  covered?: number
  open?: boolean
}

export interface Scene {
  id: string
  heading: string
}

export interface SessionDiff {
  planned: Scene[]
  covered: Scene[]
  /** Meant and not reached. */
  missed: Scene[]
  /** Reached and never planned -- where a campaign actually leaves the book. */
  unplanned: Scene[]
}

export interface MapRow {
  id: string
  name: string
  place_id: string
  place: string
  asset_id: string
  origin: string
}

export interface Pin {
  entity_id: string
  /** What this reader may call it. A player gets the alias, never the true name. */
  name: string
  labels: string[]
  x: number
  y: number
  /** DM view only. */
  plane?: string
  note?: string
  /** The pin is face-up on the map. */
  revealed?: boolean
  /** The table knows this exists. A player needs both this and `revealed` to
   *  see the pin; neither implies the other. */
  known?: boolean
  as_name?: string
}

export interface Portrait {
  id: string
  origin: string
  media_type: string
  primary: boolean
  /** Written beside the property that decides it so the two cannot drift. */
  caption: string
}

export interface Vitals {
  hp_current: number
  hp_max: number
  temp: number
  hit_dice_left: number
  saves_ok: number
  saves_fail: number
  conditions: string[]
  notes: string
}

export interface CharacterRow {
  id: string
  name: string
  /** Display-shaped for a non-DM: never compare to `Whoami.reader`; use `mine`. */
  player: string
  active: boolean
  mine: boolean
  vitals: Vitals
  /** States the campaign's system reads off the sheet (13th Age: staggered). */
  labels?: string[]
}

export interface CharacterOne extends CharacterRow {
  by: string
  at: string
  /** Whether the last writer is the reader; attribution shows when false and
   *  `by` is non-empty. */
  by_me: boolean
}

function query(params: Record<string, string | boolean | undefined>): string {
  const pairs = Object.entries(params).filter(([, v]) => v !== undefined && v !== '')
  return pairs.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join('&')
}

export interface Found {
  entity_id: string
  name: string
  plane: string
  labels: string[]
  named_by_book: boolean
}

export interface Held {
  item_id: string
  name: string
  plane: string
  since_session: string | null
  note: string
  /** Present on the whole-table ledger, absent when asking about one holder. */
  holder?: string
  holder_id?: string
}

export interface HeldBefore {
  holder_id: string
  holder: string
  since_session: string | null
  /** `null` while still held; `""` when it ended at an unrecorded time. */
  until_session: string | null
}

export interface Sitting {
  id: string
  on: string
  note: string
  yes: number
  no: number
  maybe: number
  seated: number
  /** Counted apart from `no`, always. Silence is not a refusal. */
  unanswered: number
  /** This reader's own answer, or `''`. The payload never names anyone else's. */
  mine: 'yes' | 'no' | 'maybe' | ''
  /** DM payload only: who said what. Not `who`, which `Sittings.tsx` uses for
   *  the viewer's identity. */
  who_said?: { yes: string[]; no: string[]; maybe: string[] }
}

export interface BookRow {
  slug: string
  title: string
  chapters: number
}

export type SystemOption = { key: string; name: string }

export interface Settings {
  system?: string
  slug: string
  name: string
  /** DM payload only. */
  owner?: string
  books: string[]
  /** DM payload only. */
  premise?: string
}

export interface Grant {
  id: string
  name: string
  labels: string[]
  /** What the table was told it is called, when that differs. */
  as_name: string
  at_session: string
}

export interface Known {
  question: string
  anchors: { entity_id: string; name: string; labels: string[] }[]
  passages: { section_id: string; heading: string; text: string; origin: string }[]
  why: string
}

export interface LogNight {
  number: number
  title: string
  held_on: string
  /** `plane` is '' for a node with none: no plane, no mark. */
  learned: { id: string; name: string; kind: 'scene' | 'who'; plane: string }[]
}

/** One row of the Cast room. `portrait` is an asset id or '', joined server-side
 *  to avoid one /portraits call per member. */
export type CastMember = {
  id: string
  name: string
  kind: string
  as_name: string
  at_session: string
  blurb: string
  portrait: string
  /** Where the figure came from ('campaign' for a DM-authored NPC). Unrelated
   *  to `as_name`, which belongs to the reveal. */
  plane: string
}

export const tableAPI = {
  /** The adventure so far, open to the table: it reports grants, and a grant
   *  is the permission. */
  log(campaign: string): Promise<{ log: LogNight[] }> {
    return getJSON(`/table/log?${query({ campaign })}`)
  },

  /** What this table has been told, quoted back. No model in the loop. */
  ask(campaign: string, q: string): Promise<Known> {
    return getJSON(`/table/ask?${query({ campaign, q })}`)
  },

  /** Everything this table has been shown. A grant ("the table knows this
   *  exists") is distinct from a pin's `revealed` ("on the map"); collapsing
   *  them would leak one through the other. */
  revealed(campaign: string): Promise<{ revealed: Grant[] }> {
    return getJSON(`/table/revealed?${query({ campaign })}`)
  },

  tellTable(campaign: string, target: string, asName = '', atSession = '') {
    return postTo<{ id: string; as_name: string }>('/table/reveal', {
      campaign, target, as_name: asName, at_session: atSession,
    })
  },

  conceal(campaign: string, target: string) {
    return send(`${API_BASE}/table/reveal?${query({ campaign, target })}`, {
      method: 'DELETE',
    })
  },

  books(): Promise<{ books: BookRow[]; systems: SystemOption[] }> {
    return getJSON('/table/books')
  },

  settings(campaign: string): Promise<Settings> {
    return getJSON(`/table/settings?${query({ campaign })}`)
  },

  /** Make a table. The reader who makes it owns it. */
  createTable(campaign: string, name: string, book = '', system = '') {
    return postTo<Settings>('/table/create', { campaign, name, book, system })
  },

  saveSettings(body: {
    campaign: string
    name?: string
    book?: string
    premise?: string
  }) {
    return postTo<Settings>('/table/settings', body)
  },

  dropBook(campaign: string, book: string) {
    return send(`${API_BASE}/table/settings/book?${query({ campaign, book })}`, {
      method: 'DELETE',
    })
  },

  sittings(campaign: string): Promise<{ sittings: Sitting[] }> {
    return getJSON(`/table/sittings?${query({ campaign })}`)
  },

  propose(campaign: string, on: string, note = '') {
    return postTo<{ id: string; on: string }>('/table/sitting', {
      campaign, on, note,
    })
  },

  withdraw(campaign: string, sitting: string) {
    return send(`${API_BASE}/table/sitting?${query({ campaign, sitting })}`, {
      method: 'DELETE',
    })
  },

  /** Takes no answerer: the server reads it from the seat. */
  answerSitting(campaign: string, sitting: string, answer: 'yes' | 'no' | 'maybe') {
    return postTo<{ answer: string }>('/table/sitting/answer', {
      campaign, sitting, answer,
    })
  },

  /** `hb:<campaign>:the-party`, an ordinary entity, so no separate party call. */
  partyId(campaign: string): string {
    return `hb:${campaign}:the-party`
  },

  inventory(campaign: string, holder = ''): Promise<{ held: Held[] }> {
    return getJSON(`/table/inventory?${query({ campaign, holder })}`)
  },

  provenance(campaign: string, item: string): Promise<{ held_by: HeldBefore[] }> {
    return getJSON(`/table/inventory/provenance?${query({ campaign, item })}`)
  },

  give(campaign: string, item: string, holder: string, atSession = '') {
    return postTo<{ holder: string; item: string }>('/table/inventory/give', {
      campaign, item, holder, at_session: atSession,
    })
  },

  drop(campaign: string, item: string, holder: string, atSession = '') {
    return postTo<{ dropped: number }>('/table/inventory/drop', {
      campaign, item, holder, at_session: atSession,
    })
  },

  /** Every character at the table. `mine`/`active` are the server's answers. */
  characters(campaign: string): Promise<{ characters: CharacterRow[] }> {
    return getJSON(`/table/characters?${query({ campaign })}`)
  },

  character(campaign: string, pc: string): Promise<CharacterOne> {
    return getJSON(`/table/character?${query({ campaign, pc })}`)
  },

  createCharacter(campaign: string, name: string, hpMax: number) {
    return postTo<{ id: string; name: string; active: boolean }>(
      '/table/character', { campaign, name, hp_max: hpMax })
  },

  /** Own seat only -- the server refuses everyone else, DM included. */
  chooseCharacter(campaign: string, pc: string) {
    return postTo<{ id: string; name: string }>(
      '/table/character/active', { campaign, pc })
  },

  writeVitals(campaign: string, pc: string, patch: Partial<Vitals>) {
    return postTo<{ vitals: Vitals }>(
      '/table/character/state', { campaign, pc, ...patch })
  },

  /** Something to pin, portray, or open, scoped to this table's books plus
   *  what it wrote. */
  search(campaign: string, q: string, label = ''): Promise<{ found: Found[] }> {
    return getJSON(`/table/search?${query({ campaign, q, label })}`)
  },

  /** The URL of an asset's bytes. Content-addressed. */
  assetURL(assetId: string): string {
    return `${API_BASE}/table/asset/${encodeURIComponent(assetId)}`
  },

  whoami(campaign: string): Promise<Whoami> {
    return getJSON(`/table/me?${query({ campaign })}`)
  },

  seats(campaign: string): Promise<{ seats: Seat[] }> {
    return getJSON(`/table/seats?${query({ campaign })}`)
  },

  seat(campaign: string, reader: string, role: string) {
    return postTo<Seat>('/table/seat', { campaign, reader, role })
  },

  unseat(campaign: string, reader: string) {
    return send(`${API_BASE}/table/seat?${query({ campaign, reader })}`, {
      method: 'DELETE',
    })
  },

  sessions(campaign: string): Promise<{ sessions: SessionRow[] }> {
    return getJSON(`/table/sessions?${query({ campaign })}`)
  },

  openSession(campaign: string, title = '', heldOn = '') {
    return postTo<SessionRow>('/table/session', {
      campaign, title, held_on: heldOn,
    })
  },

  plan(campaign: string, session: string, section: string) {
    return postTo<{ planned: number }>('/table/session/plan', {
      campaign, session, section,
    })
  },

  cover(campaign: string, session: string, section: string) {
    return postTo<{ covered: number }>('/table/session/cover', {
      campaign, session, section,
    })
  },

  /** What was actually said. Writes sections and mentions; mints nothing. */
  transcript(campaign: string, session: string, content: string) {
    return postTo<{
      replaced: number
      sections: number
      mentions: number
      turns: number
    }>('/table/session/transcript', { campaign, session, content })
  },

  /** Planned scenes the recording appears to have reached. Suggestions only. */
  touched(campaign: string, sessionId: string): Promise<{
    touched: { section_id: string; heading: string; names: string[]; shared: number }[]
  }> {
    return getJSON(`/table/session/touched?${query({ campaign, session_id: sessionId })}`)
  },

  diff(campaign: string, sessionId: string): Promise<SessionDiff> {
    return getJSON(`/table/session/diff?${query({ campaign, session_id: sessionId })}`)
  },

  maps(campaign: string): Promise<{ maps: MapRow[] }> {
    return getJSON(`/table/maps?${query({ campaign })}`)
  },

  createMap(campaign: string, name: string, place: string, asset: string) {
    return postTo<{ id: string; name: string }>('/table/map', {
      campaign, name, place, asset,
    })
  },

  cast(campaign: string): Promise<{ cast: CastMember[] }> {
    return getJSON(`/table/cast?${query({ campaign })}`)
  },

  /** The atlas. A player sees only maps of places they were told about.
   *  `preview` asks for the player's view; never the reverse. */
  pins(campaign: string, mapId: string, preview = false): Promise<{
    pins: Pin[]
    as_player: boolean
  }> {
    return getJSON(`/table/map/pins?${query({ campaign, map_id: mapId, preview })}`)
  },

  pin(campaign: string, map: string, entity: string, x: number, y: number) {
    return postTo<Pin>('/table/map/pin', { campaign, map, entity, x, y })
  },

  unpin(campaign: string, mapId: string, entity: string) {
    return send(
      `${API_BASE}/table/map/pin?${query({ campaign, map_id: mapId, entity })}`,
      { method: 'DELETE' },
    )
  },

  reveal(campaign: string, map: string, entity: string, revealed: boolean, asName = '') {
    return postTo<{ revealed: boolean }>('/table/map/reveal', {
      campaign, map, entity, revealed, as_name: asName,
    })
  },

  portraits(entityId: string, campaign: string): Promise<{ portraits: Portrait[] }> {
    return getJSON(`/table/portraits?${query({ entity_id: entityId, campaign })}`)
  },

  /** Ask for a picture. Stores nothing; `keepPortrait` is the apply. */
  draftPortrait(campaign: string, entityId: string, note = '') {
    return postTo<{ prompt: string; generator: string; image: string }>(
      '/table/portrait/draft', { campaign, entity_id: entityId, note })
  },

  /** Store the draft the DM chose. The route can only stamp it `generated`. */
  keepPortrait(body: {
    campaign: string
    entityId: string
    prompt: string
    generator: string
    image: string
  }) {
    return postTo<Portrait>('/table/portrait/keep', {
      campaign: body.campaign, entity_id: body.entityId,
      prompt: body.prompt, generator: body.generator, image: body.image,
    })
  },

  /** Send the bytes. The route cannot record them as anything but yours. */
  async upload(campaign: string, file: File): Promise<Portrait> {
    const form = new FormData()
    form.append('file', file)
    // No `Content-Type`: `fetch` sets it with the multipart boundary.
    const response = await send(
      `${API_BASE}/table/asset/upload?${query({ campaign })}`,
      { method: 'POST', body: form },
    )
    if (!response.ok) {
      throw new Error(readableDetail(await response.json().catch(() => null))
        || `upload failed: ${response.status}`)
    }
    return response.json()
  },

  portray(campaign: string, entity: string, asset: string) {
    return postTo<{ portrayed: number }>('/table/portray', {
      campaign, entity, asset,
    })
  },
}
