// The pipeline is a picture of the manifest, not a second store: one node per
// process, one edge per `depends_on` entry. Everything here is pure so the
// browser draws the same rows the Mermaid export serialises, and so a test can
// check the layout without React or a DOM.
import { title } from './labels'

export type DependsProcess = { depends_on?: string[] }
export type Node = { id: string; label: string; affected: boolean; review: boolean }
export type Edge = { from: string; to: string; cycle: boolean }
export type Row = { row: number; nodes: Node[] }
export type Graph = { rows: Row[]; edges: Edge[] }
export type State = { affected?: number; review?: boolean }

export const NODE_HEIGHT = 36
export const ROW_GAP = 64
export const NODE_GAP = 24
export const MIN_WIDTH = 120
export const MAX_WIDTH = 240

// Manifest ids are the canonical record (`preprocessing`, `leakage-scenario`),
// so they keep their spelling. A node's label is the id with hyphens opened out
// and its first letter capitalised, which is the title the document view and
// the cards already use: `leakage-scenario` reads "Leakage scenario" here too.
export const label = title

// Every name is known before the walk starts, so a dependency on a process the
// manifest does not declare still gets a node and a row instead of a dangling
// edge. Manifest order first, then undeclared names in the order they appear.
function names(processes: Record<string, DependsProcess>): string[] {
  const ids = Object.keys(processes)
  const known = new Set(ids)
  for (const process of Object.values(processes))
    for (const dependency of process.depends_on ?? [])
      if (!known.has(dependency)) {
        known.add(dependency)
        ids.push(dependency)
      }
  return ids
}

const deps = (processes: Record<string, DependsProcess>, id: string) =>
  processes[id]?.depends_on ?? []

// Depth-first with three marks. A finished node hands its row back from the
// memo; a node still on the stack closes a cycle, so that dependency is skipped
// here and drawn as an edge marked `cycle`. This never recurses forever and
// never throws, which is what keeps a cyclic manifest renderable.
export function depths(processes: Record<string, DependsProcess>): Record<string, number> {
  const rows: Record<string, number> = {}
  const onStack = new Set<string>()
  const visit = (id: string): number => {
    if (id in rows) return rows[id]
    onStack.add(id)
    let depth = 0
    for (const dependency of deps(processes, id)) {
      if (onStack.has(dependency)) continue
      depth = Math.max(depth, 1 + visit(dependency))
    }
    onStack.delete(id)
    rows[id] = depth
    return depth
  }
  for (const id of names(processes)) visit(id)
  return rows
}

// An edge from -> to is part of a loop exactly when `to` reaches `from` by
// following dependencies. In a ring every edge is on the loop, so every ring
// edge is marked; the memo keeps a long chain from re-walking its tail.
function reaches(
  processes: Record<string, DependsProcess>,
  memo: Map<string, boolean>,
): (start: string, target: string) => boolean {
  return (start, target) => {
    const key = start + '\u0000' + target
    if (memo.has(key)) return memo.get(key) as boolean
    const queue = [start]
    const seen = new Set<string>()
    let found = false
    while (queue.length && !found) {
      const id = queue.shift() as string
      if (id === target) found = true
      else if (!seen.has(id)) {
        seen.add(id)
        queue.push(...deps(processes, id))
      }
    }
    memo.set(key, found)
    return found
  }
}

// Edges follow each process's own `depends_on` order, a process to each one it
// depends on, so the edge set is exactly the manifest's entry set.
export function edges(processes: Record<string, DependsProcess>): Edge[] {
  const seen = new Set<string>()
  const cycle = reaches(processes, new Map())
  return Object.entries(processes).flatMap(([from, process]) =>
    (process.depends_on ?? []).flatMap(to => {
      const key = from + '\u0000' + to
      if (seen.has(key)) return []
      seen.add(key)
      return [{ from, to, cycle: to === from || cycle(to, from) }]
    }))
}

// The rendered graph: rows top to bottom by depth, manifest order within a row.
// One node per process, in manifest order, each carrying the review state the
// cards show.
export function layout(
  processes: Record<string, DependsProcess>,
  state: (id: string) => State = () => ({}),
): Graph {
  const rows = new Map<number, Node[]>()
  const depth = depths(processes)
  for (const id of Object.keys(processes)) {
    const affected = Math.max(0, state(id).affected ?? 0)
    const node: Node = {
      id,
      label: label(id),
      affected: affected > 0,
      review: affected > 0 && (state(id).review ?? false),
    }
    rows.set(depth[id], [...(rows.get(depth[id]) ?? []), node])
  }
  return {
    rows: [...rows.entries()]
      .sort(([a], [b]) => a - b)
      .map(([row, nodes]) => ({ row, nodes })),
    edges: edges(processes),
  }
}

// A node is its name's width plus 32 pixels of padding, clamped to [120, 240].
// Past the maximum the label is ellipsised and the full text stays in `title`.
// Widths add exactly, so a row wraps identically in every browser; the guess is
// a measured table for common labels that falls back to a fair estimate.
export function nodeWidth(text: string, measure: (text: string) => number): number {
  return Math.round(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, measure(text) + 32)))
}

const WIDE = /[MWmw@%&#]/
export function estimatedWidth(text: string): number {
  const units = [...text].reduce((sum, character) => sum
    + (character === ' ' ? 4.1 : WIDE.test(character) ? 12.5 : /[A-Z]/.test(character) ? 9.5 : 8.4), 0)
  return Math.round(units * 100) / 100
}

export type Placed = { row: number; band: number; x: number; width: number }
export type Placement = { graph: Graph; placed: Map<string, Placed>; height: number; bands: number }

// Screen geometry for a graph. `width` is the container the row may occupy: a
// row wider than it wraps at the edge, and a wrapped piece sits on its own band
// so nothing overlaps. Rows of different depths are one 64px gap apart.
export function place(graph: Graph, width: number, measure: (text: string) => number): Placement {
  const placed = new Map<string, Placed>()
  let band = 0
  const rows = graph.rows.map(({ row, nodes }) => {
    // Wrap into bands first, then centre each band. Centring after wrapping
    // means a short row of roots sits over its child instead of sweeping an
    // edge across the whole width.
    const bandsOf: { id: string; width: number }[][] = []
    let current: { id: string; width: number }[] = []
    let used = 0
    for (const node of nodes) {
      const measured = nodeWidth(node.label, measure)
      if (current.length && used + measured > width) {
        bandsOf.push(current)
        current = []
        used = 0
      }
      current.push({ id: node.id, width: measured })
      used += measured + NODE_GAP
    }
    if (current.length) bandsOf.push(current)
    for (const bandNodes of bandsOf) {
      const total = bandNodes.reduce((sum, n) => sum + n.width, 0) + (bandNodes.length - 1) * NODE_GAP
      let x = total <= width ? Math.round((width - total) / 2) : 0
      for (const node of bandNodes) {
        placed.set(node.id, { row, band, x, width: node.width })
        x += node.width + NODE_GAP
      }
      band++
    }
    return { row, nodes }
  })
  const bands = Math.max(0, band)
  return { graph: { rows, edges: graph.edges }, placed, bands, height: bandHeight(bands) }
}

export const bandHeight = (bands: number) =>
  bands ? bands * NODE_HEIGHT + (bands - 1) * ROW_GAP : 0

// The exported picture. It is built from the same graph the browser draws, so
// the file cannot claim a dependency the pipeline does not show. A cycle is a
// dashed arrow, the Mermaid equivalent of `data-cycle`.
export const MERMAID_PATH = 'docs/design/pipeline.mmd'

export function flowchart(
  processes: Record<string, DependsProcess>,
  state?: (id: string) => State,
): string {
  const graph = layout(processes, state)
  const lines = ['flowchart TD']
  for (const { nodes } of graph.rows)
    for (const node of nodes) lines.push(`  ${node.id}["${node.label}"]`)
  const solid = graph.edges.filter(edge => !edge.cycle)
  const cycles = graph.edges.filter(edge => edge.cycle)
  for (const edge of solid) lines.push(`  ${edge.from} --> ${edge.to}`)
  for (const edge of cycles) lines.push(`  ${edge.from} -.->|cycle| ${edge.to}`)
  return lines.join('\n') + '\n'
}

export function criticalPath(processes: Record<string, DependsProcess>): string[] {
  const ids = Object.keys(processes)
  if (!ids.length) return []
  const memo = new Map<string, string[]>()
  const onStack = new Set<string>()
  const visit = (id: string): string[] => {
    if (memo.has(id)) return memo.get(id)!
    onStack.add(id)
    let best: string[] = []
    for (const dep of deps(processes, id)) {
      if (!(dep in processes) || onStack.has(dep)) continue
      const chain = visit(dep)
      if (chain.length > best.length) best = chain
    }
    onStack.delete(id)
    const result = [...best, id]
    memo.set(id, result)
    return result
  }
  let winner: string[] = []
  for (const id of ids) {
    const chain = visit(id)
    if (chain.length > winner.length) winner = chain
  }
  return winner
}

export function affectedSubgraph(
  processes: Record<string, DependsProcess>,
  isAffected: (id: string) => boolean,
): Record<string, DependsProcess> {
  const selected = new Set(Object.keys(processes).filter(isAffected))
  const result: Record<string, DependsProcess> = {}
  for (const [id, proc] of Object.entries(processes)) {
    if (!selected.has(id)) continue
    result[id] = {
      ...proc,
      depends_on: (proc.depends_on ?? []).filter(dep => selected.has(dep)),
    }
  }
  return result
}
