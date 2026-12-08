'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { SubgraphView } from '@/lib/api'
import { HOW_COLOUR, NOT_HELD } from './subgraph-legend'

/**
 * The working set drawn as a graph: held nodes plus the unheld far ends of
 * their edges, so recurrence (five relationships landing on one castle) shows.
 *   ledger -- what exactly is the model reading, line by line
 *   graph  -- what is this conversation actually circling
 */

type Held = SubgraphView['nodes'][number]

type Node = {
  id: string
  label: string
  /** The held record, or null for a name known only through a relationship. */
  held: Held | null
  degree: number
  /** Written by the simulation. Reused across turns so the picture does not
   *  re-scramble (see `previous`). */
  x?: number
  y?: number
  vx?: number
  vy?: number
  /** Set only on edgeless nodes, which the simulation is not allowed to place
   *  (see `parkIsolated`). d3 treats fx/fy as a pin. */
  fx?: number
  fy?: number
}

type Link = {
  source: string
  target: string
  /** Every relationship between this pair, collapsed into one line (count in
   *  width, detail on hover). Empty for a pair the book only names together. */
  rels: { type: string; status: string; from: string }[]
  accepted: number
  /** How many sentences name both; 0 if none. A typed relationship wins the
   *  line style; dashed means co-occurrence is all that is known. */
  sentences: number
}

/** Unordered pair key; direction is kept per relationship in `from`.
 *  `::`, not NUL: a NUL in the source makes git treat the file as binary. */
function pairKey(a: string, b: string): string {
  return a < b ? `${a}::${b}` : `${b}::${a}`
}

/** Where a name sat last turn. */
type Seat = { x: number; y: number }

function build(
  view: SubgraphView,
  seats: Map<string, Seat>,
): { nodes: Node[]; links: Link[] } {
  const held = new Map(view.nodes.map((n) => [n.name, n]))
  const degree = new Map<string, number>()
  const bump = (name: string) => degree.set(name, (degree.get(name) ?? 0) + 1)

  const pairs = new Map<string, Link>()
  for (const edge of view.edges) {
    bump(edge.source)
    bump(edge.target)
    const key = pairKey(edge.source, edge.target)
    const rel = { type: edge.rel_type, status: edge.status, from: edge.source }
    const existing = pairs.get(key)
    if (existing) {
      existing.rels.push(rel)
      if (edge.status === 'accepted') existing.accepted += 1
    } else {
      pairs.set(key, {
        source: edge.source,
        target: edge.target,
        rels: [rel],
        accepted: edge.status === 'accepted' ? 1 : 0,
        sentences: 0,
      })
    }
  }

  // The sentence layer, folded onto existing pairs or added. Both ends are
  // held by construction, so this never introduces a node.
  for (const pair of view.together ?? []) {
    const key = pairKey(pair.source, pair.target)
    const existing = pairs.get(key)
    if (existing) {
      existing.sentences += pair.sentences
    } else {
      bump(pair.source)
      bump(pair.target)
      pairs.set(key, {
        source: pair.source,
        target: pair.target,
        rels: [],
        accepted: 0,
        sentences: pair.sentences,
      })
    }
  }

  // Held nodes first, then unheld far ends. A held node with no edges still
  // gets a dot: "held and connected to nothing" is worth seeing.
  const names = new Set<string>(view.nodes.map((n) => n.name))
  for (const edge of view.edges) {
    names.add(edge.source)
    names.add(edge.target)
  }

  const nodes: Node[] = [...names].map((name) => ({
    id: name,
    label: name,
    held: held.get(name) ?? null,
    degree: degree.get(name) ?? 0,
  }))

  parkIsolated(nodes)
  for (const node of nodes) {
    if (node.fx !== undefined) continue
    const seat = seats.get(node.id)
    if (seat) {
      node.x = seat.x
      node.y = seat.y
    }
  }
  return { nodes, links: [...pairs.values()] }
}

/**
 * Pin every edgeless node to an outer ring, out of the simulation's hands.
 *
 * Left to d3 they fly to the corners and `zoomToFit` shrinks the cluster to
 * frame them. A ring says what is true: held, connected to nothing here.
 */
function parkIsolated(nodes: Node[]): void {
  const loose = nodes.filter((n) => n.degree === 0)
  // Clear a pin from last turn, or a now-connected node stays frozen.
  for (const node of nodes) {
    node.fx = undefined
    node.fy = undefined
  }
  if (loose.length === 0) return

  // A first guess so they are pinned before the first tick; `ringIsolated`
  // replaces it once the cluster settles.
  place(loose, 110 + Math.min(nodes.length - loose.length, 40) * 7, 0, 0)
}

function place(loose: Node[], radius: number, cx: number, cy: number): void {
  loose.forEach((node, i) => {
    const angle = (2 * Math.PI * i) / loose.length - Math.PI / 2
    node.fx = cx + radius * Math.cos(angle)
    node.fy = cy + radius * Math.sin(angle)
    node.x = node.fx
    node.y = node.fy
  })
}

/**
 * Re-seat the parked nodes just outside the settled cluster. Too wide a ring
 * shrinks the cluster, since the fit must frame the ring.
 */
function ringIsolated(nodes: Node[]): void {
  const loose = nodes.filter((n) => n.degree === 0)
  const linked = nodes.filter((n) => n.degree > 0)
  if (loose.length === 0 || linked.length === 0) return

  let cx = 0
  let cy = 0
  for (const node of linked) {
    cx += node.x ?? 0
    cy += node.y ?? 0
  }
  cx /= linked.length
  cy /= linked.length

  let reach = 0
  for (const node of linked) {
    reach = Math.max(reach, Math.hypot((node.x ?? 0) - cx, (node.y ?? 0) - cy))
  }
  // Clear of the outermost node and its label, and no further.
  place(loose, reach + 34, cx, cy)
}

/** What one line says, in as few characters as fit on it. Unlabelled lines
 *  read "enemy" and "member" as the same grey line. */
function linkLabel(link: Link): string {
  if (link.rels.length === 0) return 'together'
  const first = link.rels[0].type
  return link.rels.length === 1 ? first : `${first} +${link.rels.length - 1}`
}

function radius(node: Node): number {
  // Held nodes read as anchors whatever their degree; unheld ones grow with
  // recurrence, because a name three relationships land on is the signal.
  const base = node.held ? 5 : 2.5
  return base + Math.min(node.degree, 9) * 0.45
}

function colour(node: Node): string {
  if (!node.held) return NOT_HELD
  return HOW_COLOUR[node.held.how] ?? '#d4d4d4'
}

export function SubgraphGraph({ view }: { view: SubgraphView }) {
  // Imported in an effect, not `next/dynamic`: the library needs the browser,
  // and next/dynamic's wrapper does not pass the ref `zoomToFit` needs.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const [ForceGraph2D, setForceGraph2D] = useState<any>(null)
  useEffect(() => {
    let live = true
    import('react-force-graph-2d').then((module) => {
      // The updater form, or React calls the component as a lazy initialiser.
      if (live) setForceGraph2D(() => module.default)
    })
    return () => {
      live = false
    }
  }, [])

  const holder = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  const [hover, setHover] = useState<{ node: Node | null; link: Link | null }>({
    node: null,
    link: null,
  })

  // The pane is resizable, so size is measured, not hardcoded.
  useEffect(() => {
    const element = holder.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setSize({ width: Math.floor(width), height: Math.floor(height) })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Last turn's positions by name, so the picture doesn't reshuffle.
  const [previous] = useState(() => new Map<string, Seat>())

  // Seating happens inside `build`: the simulation mutates these nodes every
  // tick, so the seat store cannot be a ref read during render.
  const data = useMemo(() => build(view, previous), [view, previous])

  useEffect(() => {
    return () => {
      // Read back after the simulation has moved them, not at build time.
      for (const node of data.nodes) {
        if (typeof node.x === 'number' && typeof node.y === 'number') {
          previous.set(node.id, { x: node.x, y: node.y })
        }
      }
    }
  }, [data, previous])

  const paintNode = useCallback(
    (node: Node, ctx: CanvasRenderingContext2D, scale: number) => {
      const r = radius(node)
      ctx.beginPath()
      ctx.arc(node.x ?? 0, node.y ?? 0, r, 0, 2 * Math.PI)
      ctx.fillStyle = colour(node)
      ctx.fill()
      if (node.held) {
        // A dark ring, so a held dot stays distinct where the neighbourhood
        // crowds around it.
        ctx.lineWidth = 1.5 / scale
        ctx.strokeStyle = '#0a0a0a'
        ctx.stroke()
      }

      // Divided by scale so type stays one size on screen at every zoom.
      const font = 11 / scale
      ctx.font = `${font}px ui-sans-serif, system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      ctx.fillStyle = node.held ? '#e5e5e5' : '#8a8a8a'
      ctx.fillText(node.label, node.x ?? 0, (node.y ?? 0) + r + 2 / scale)
    },
    [],
  )

  const paintLink = useCallback(
    (link: Link, ctx: CanvasRenderingContext2D, scale: number) => {
      // Zoom-gated: at a distance labels smear; they appear as you lean in.
      if (scale < 1.1) return
      const a = link.source as unknown as Node
      const b = link.target as unknown as Node
      if (typeof a?.x !== 'number' || typeof b?.x !== 'number') return

      const text = linkLabel(link)
      const font = 8 / scale
      ctx.font = `${font}px ui-sans-serif, system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      const x = ((a.x ?? 0) + (b.x ?? 0)) / 2
      const y = ((a.y ?? 0) + (b.y ?? 0)) / 2

      // Knocked out of the line: an edge through a label is worse than none.
      const width = ctx.measureText(text).width
      ctx.fillStyle = '#0a0a0a'
      ctx.fillRect(x - width / 2 - 1 / scale, y - font / 2, width + 2 / scale, font)
      ctx.fillStyle = link.rels.length === 0
        ? '#5b7fa8'
        : link.accepted > 0
          ? '#c8c8c8'
          : '#6b6b6b'
      ctx.fillText(text, x, y)
    },
    [],
  )

  const paintPointerArea = useCallback(
    (node: Node, hitColour: string, ctx: CanvasRenderingContext2D) => {
      ctx.beginPath()
      ctx.arc(node.x ?? 0, node.y ?? 0, radius(node) + 3, 0, 2 * Math.PI)
      ctx.fillStyle = hitColour
      ctx.fill()
    },
    [],
  )

  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const graph = useRef<any>(null)
  // Refit once per (data, size); otherwise settling re-triggers the fit and
  // the view creeps.
  const fitted = useRef('')
  const fitKey = `${view.turn}:${data.nodes.length}:${size.width}x${size.height}`

  const fit = useCallback(() => {
    if (fitted.current === fitKey) return
    fitted.current = fitKey
    // Fill the pane; `maxZoom` stops a one-node subgraph magnifying without
    // limit.
    ringIsolated(data.nodes)
    graph.current?.zoomToFit(400, 48)
  }, [fitKey, data])

  // Default forces pack the layout too tight to fill the pane under
  // `maxZoom`; spreading it also separates the labels.
  useEffect(() => {
    if (!ForceGraph2D) return
    graph.current?.d3Force('charge')?.strength(-220)
    graph.current?.d3Force('link')?.distance(60)
  }, [ForceGraph2D, data])

  // A drag or a pane resize should re-fit, but only after the layout settles.
  useEffect(() => {
    fitted.current = ''
  }, [fitKey])

  const detail = hover.node
    ? nodeDetail(hover.node)
    : hover.link
      ? linkDetail(hover.link)
      : ''

  return (
    <div className="flex h-full flex-col">
      <div ref={holder} className="min-h-0 flex-1">
        {ForceGraph2D && size.width > 0 && size.height > 0 && (
          <ForceGraph2D
            ref={graph}
            width={size.width}
            height={size.height}
            graphData={data}
            onEngineStop={fit}
            backgroundColor="rgba(0,0,0,0)"
            nodeCanvasObject={paintNode}
            nodePointerAreaPaint={paintPointerArea}
            onNodeHover={(node: Node | null) => setHover({ node, link: null })}
            onLinkHover={(link: Link | null) => setHover({ node: null, link })}
            // Solid lines are relationships; dashed is only "named in one sentence",
            // which must not be read as more (see `cooccurrence`).
            linkColor={(link: Link) =>
              link.rels.length === 0
                ? '#5b7fa8'
                : link.accepted > 0
                  ? '#8a8a8a'
                  : '#3f3f3f'
            }
            linkLineDash={(link: Link) => (link.rels.length === 0 ? [3, 3] : null)}
            linkCanvasObjectMode={() => 'after'}
            linkCanvasObject={paintLink}
            linkWidth={(link: Link) =>
              link.rels.length === 0
                ? Math.min(0.5 + link.sentences * 0.35, 2)
                : Math.min(0.6 + link.rels.length * 0.55, 4)
            }
            // Long enough that a hub's neighbours ring it instead of piling on.
            linkDirectionalArrowLength={0}
            d3VelocityDecay={0.35}
            cooldownTicks={90}
            warmupTicks={20}
            enableNodeDrag
            minZoom={0.4}
            // Also caps `zoomToFit`; only binds for a lone held node.
            maxZoom={8}
          />
        )}
      </div>
      {/* One strip, not a tooltip: a following box covers the neighbours
          you are comparing. */}
      <p className="h-8 shrink-0 truncate border-t border-line px-3 py-2 text-meta text-ink-dim">
        {detail || 'Hover a name or a line. Drag to rearrange, scroll to zoom.'}
      </p>
    </div>
  )
}

function nodeDetail(node: Node): string {
  if (!node.held) {
    const times = node.degree === 1 ? 'one relationship' : `${node.degree} relationships`
    return `${node.label} — named in ${times}, not held`
  }
  const labels = node.held.labels.join('/')
  const where = `${labels}, ${node.held.how}, turn ${node.held.turn}`
  // The ring needs to explain itself, or being flung to the edge reads as a
  // layout accident rather than the fact it is.
  return node.degree === 0
    ? `${node.label} — ${where}; still held, but no relationships in the working set`
    : `${node.label} — ${where}`
}

function linkDetail(link: Link): string {
  const sentences =
    link.sentences === 0
      ? ''
      : `named together in ${link.sentences} sentence${link.sentences === 1 ? '' : 's'}`
  if (link.rels.length === 0) {
    // No relationship type at all; say so, so it is not read as one.
    return `${link.source} / ${link.target}:  ${sentences} — no relationship recorded`
  }
  const shown = link.rels
    .slice(0, 6)
    .map((r) => `${r.from === link.source ? '→' : '←'} ${r.type}${r.status === 'accepted' ? '' : '?'}`)
    .join('  ')
  const more = link.rels.length > 6 ? `  +${link.rels.length - 6} more` : ''
  // `?` marks a guessed relationship; many are wrong, so don't imply otherwise.
  const also = sentences ? `;  ${sentences}` : ''
  return `${link.source} / ${link.target}:  ${shown}${more}${also}`
}
