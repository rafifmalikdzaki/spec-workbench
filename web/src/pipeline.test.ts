import { expect, test } from 'vitest'
import { depths, edges, estimatedWidth, flowchart, layout, nodeWidth, place } from './pipeline'

// The layout is the export: both read this function, so these tests pin the
// picture and the file at once. No React, no DOM.

const rows = (processes: Record<string, { depends_on?: string[] }>) =>
  Object.fromEntries(layout(processes).rows.map(({ row, nodes }) => [row, nodes.map(node => node.id)]))

test('depth is one below the deepest dependency: no dependency is row 0, a chain steps by one', () => {
  const chain = { a: {}, b: { depends_on: ['a'] }, c: { depends_on: ['b'] } }
  expect(depths(chain)).toEqual({ a: 0, b: 1, c: 2 })
  expect(rows(chain)).toEqual({ 0: ['a'], 1: ['b'], 2: ['c'] })
})

test('a diamond places the join below both arms, on its deepest dependency', () => {
  const diamond = {
    input: {},
    left: { depends_on: ['input'] },
    right: { depends_on: ['input', 'left'] },
    join: { depends_on: ['left', 'right'] },
  }
  expect(depths(diamond)).toEqual({ input: 0, left: 1, right: 2, join: 3 })
})

test('a cycle is skipped for depth, drawn as an edge with data-cycle, and never throws', () => {
  const cyclic = { a: { depends_on: ['b'] }, b: { depends_on: ['a'] }, c: { depends_on: ['b'] } }
  const depth = depths(cyclic)
  expect(depth).toEqual({ a: 1, b: 0, c: 1 })
  const drawn = edges(cyclic)
  expect(drawn).toEqual([
    { from: 'a', to: 'b', cycle: true },
    { from: 'b', to: 'a', cycle: true },
    { from: 'c', to: 'b', cycle: false },
  ])
  // A self-dependency is a one-node cycle, not a hang.
  expect(edges({ a: { depends_on: ['a'] } })).toEqual([{ from: 'a', to: 'a', cycle: true }])
  // Every edge of a ring is on the ring, so all three are marked dashed.
  const ring = { a: { depends_on: ['b'] }, b: { depends_on: ['c'] }, c: { depends_on: ['a'] }, d: {} }
  expect(edges(ring).map(edge => edge.cycle)).toEqual([true, true, true])
  expect(depths(ring).d).toBe(0)
})

test('ties keep manifest order within a row, and an undeclared dependency still counts for depth', () => {
  const flat = { metrics: {}, analysis: {}, input: {}, loss: {} }
  expect(rows(flat)).toEqual({ 0: ['metrics', 'analysis', 'input', 'loss'] })
  const dangling = { modeling: { depends_on: ['ghost'] } }
  expect(rows(dangling)).toEqual({ 1: ['modeling'] })
  expect(edges(dangling)).toEqual([{ from: 'modeling', to: 'ghost', cycle: false }])
  expect(flowchart(dangling).trim().split('\n')).toEqual([
    'flowchart TD', '  modeling["Modeling"]', '  modeling --> ghost',
  ])
})

test('every depends_on entry is one edge, in manifest order; duplicates are drawn once', () => {
  const manifest = {
    input: {},
    preprocessing: { depends_on: ['input'] },
    modeling: { depends_on: ['preprocessing', 'loss', 'architecture', 'loss'] },
    loss: {},
    architecture: {},
  }
  expect(edges(manifest)).toEqual([
    { from: 'preprocessing', to: 'input', cycle: false },
    { from: 'modeling', to: 'preprocessing', cycle: false },
    { from: 'modeling', to: 'loss', cycle: false },
    { from: 'modeling', to: 'architecture', cycle: false },
  ])
})

test('a node is its name plus 32 pixels, no narrower than 120 and no wider than 240', () => {
  expect(nodeWidth('Metrics', () => 70)).toBe(120)
  expect(nodeWidth('Metrics', () => 100)).toBe(132)
  expect(nodeWidth('A very long process name indeed', () => 300)).toBe(240)
})

test('a row wider than the container wraps onto a band of its own, 24px apart, rows 64px apart', () => {
  const graph = layout({ a: {}, b: {}, c: {} })
  const fixed = () => 88 // 120 each
  const one = place(graph, 500, fixed)
  expect(one.bands).toBe(1)
  // A band that fits is centred, so only the gaps are fixed: 24px between nodes.
  const xs = [...one.placed.values()].map(at => at.x)
  // Compare each node with the one before it. Written from the original array
  // on both sides, so the sliced index can never be mistaken for the original.
  const gaps = xs.slice(1).map((x, i) => x - xs[i])
  expect(gaps).toEqual([144, 144])
  expect(one.height).toBe(36)
  // Three 120px nodes need 408px; at 300px the third starts a second band.
  const wrapped = place(graph, 300, fixed)
  const bandsOf = [...wrapped.placed.entries()].map(([id, at]) => [id, at.band])
  expect(bandsOf).toEqual([['a', 0], ['b', 0], ['c', 1]])
  expect(wrapped.height).toBe(36 * 2 + 64)
  // The estimate is a stand-in before any measuring, and it grows with the name.
  expect(estimatedWidth('Input')).toBeGreaterThan(estimatedWidth('Lo'))
})

test('the export is the drawn graph: one node per process, one arrow per dependency, cycles dashed', () => {
  const manifest: Record<string, { depends_on?: string[] }> = {
    input: {}, preprocessing: { depends_on: ['input'] }, loop: { depends_on: ['preprocessing'] },
  }
  manifest.preprocessing.depends_on!.push('loop')
  const text = flowchart(manifest)
  const lines = text.trim().split('\n')
  expect(lines[0]).toBe('flowchart TD')
  for (const [id, label] of [['input', 'Input'], ['preprocessing', 'Preprocessing'], ['loop', 'Loop']])
    expect(lines).toContain(`  ${id}["${label}"]`)
  expect(lines).toContain('  preprocessing --> input')
  // Both edges of the loop are on it, so both are dashed, and the arrow that
  // opens the loop is drawn before the one that closes it.
  expect(lines).toContain('  preprocessing -.->|cycle| loop')
  expect(lines).toContain('  loop -.->|cycle| preprocessing')
  expect(lines.filter(line => line.includes('-->'))).toEqual(['  preprocessing --> input'])
  expect(lines.filter(line => line.includes('-.->'))).toEqual([
    '  preprocessing -.->|cycle| loop', '  loop -.->|cycle| preprocessing',
  ])
  expect(lines.filter(line => /\[/.test(line))).toHaveLength(Object.keys(manifest).length)
  expect(lines.filter(line => line.includes('-->')).length + lines.filter(line => line.includes('-.->')).length)
    .toBe(Object.values(manifest).reduce((sum, process) => sum + (process.depends_on?.length ?? 0), 0))
  expect(text.endsWith('\n')).toBe(true)
})
