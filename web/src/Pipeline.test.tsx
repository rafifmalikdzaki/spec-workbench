// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import { clearPreviews, type Process } from './library'

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
vi.stubGlobal('ResizeObserver', ResizeObserverStub)
afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); window.sessionStorage.clear(); clearPreviews()
  vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  window.history.replaceState(null, '', '/')
})

// The brief's seven processes and their declared dependencies: one edge per
// `depends_on` entry, so six in total (input, three into modeling, metrics,
// analysis), over five rows.
const processes: Record<string, Process> = {
  input: { path: 'docs/design/input.md', owner: 'researcher', decisions: ['a'], checks: ['b'], code: ['c'], diagrams: [] },
  preprocessing: { path: 'docs/design/preprocessing.md', owner: 'researcher', depends_on: ['input'], decisions: [], checks: [], code: [], diagrams: [] },
  modeling: { path: 'docs/design/modeling.md', owner: 'researcher', depends_on: ['preprocessing', 'loss', 'architecture'], decisions: [], checks: [], code: [], diagrams: [] },
  loss: { path: 'docs/design/loss.md', owner: 'researcher', decisions: [], checks: [], code: [], diagrams: [] },
  architecture: { path: 'docs/design/architecture.md', owner: 'researcher', decisions: [], checks: [], code: [], diagrams: [] },
  metrics: { path: 'docs/design/metrics.md', owner: 'researcher', depends_on: ['modeling'], decisions: [], checks: [], code: [], diagrams: [] },
  analysis: { path: 'docs/design/analysis.md', owner: 'researcher', depends_on: ['metrics'], decisions: [], checks: [], code: [], diagrams: [] },
}
const diagrams = { 'study-activity': { kind: 'activity', path: 'docs/design/study-activity.mmd', nodes: ['a'] } }

function mockRequests() {
  const request = vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes, diagrams },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: { preprocessing: ['docs/protocol.md'] }, checks: {}, diagrams: {},
      paths: [], unmapped: [], proposals: [], dispositions: {}, stack: {},
    }) }
    return { ok: true, json: async () => ({ path: 'docs/design/preprocessing.md', kind: 'process', source: '# Preprocessing', hash: 'h' }) }
  })
  vi.stubGlobal('fetch', request)
  return request
}

const nodes = () => [...document.querySelectorAll<HTMLElement>('[data-pipeline-node]')]
const top = (id: string) => nodes().find(node => node.dataset.pipelineNode === id)!

test('the pipeline draws one node per process and one edge per depends_on entry', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  render(<App />)
  await screen.findByRole('heading', { name: 'Pipeline' })
  expect(nodes()).toHaveLength(Object.keys(processes).length)
  // Drawn by row, so document order is depth order; the set is one per process.
  expect(nodes().map(node => node.dataset.pipelineNode).sort())
    .toEqual(Object.keys(processes).sort())
  const edges = [...document.querySelectorAll<SVGPathElement>('[data-from]')]
  expect(edges).toHaveLength(Object.values(processes).reduce((sum, process) => sum + (process.depends_on?.length ?? 0), 0))
  expect(edges).toHaveLength(6)
  expect(edges.map(edge => edge.dataset.from + '>' + edge.dataset.to)).toEqual([
    'preprocessing>input', 'modeling>preprocessing', 'modeling>loss', 'modeling>architecture',
    'metrics>modeling', 'analysis>metrics',
  ])
  // No cycles in this manifest, so nothing is drawn dashed.
  expect(edges.filter(edge => edge.dataset.cycle !== undefined)).toHaveLength(0)
  // Every node is drawn below each process it depends on, row for row.
  const row = (id: string) => Number(top(id).dataset.row)
  expect(row('input')).toBe(0)
  expect(row('preprocessing')).toBe(1)
  expect(Math.max(row('loss'), row('architecture'))).toBe(0)
  expect(row('modeling')).toBe(2)
  expect(row('metrics')).toBe(3)
  expect(row('analysis')).toBe(4)
  for (const [child, deps] of Object.entries(processes).map(([id, process]) => [id, process.depends_on ?? []] as const))
    for (const dependency of deps) expect(row(child)).toBeGreaterThan(row(dependency))
})

test('a manifest cycle renders every node, marks the edge data-cycle, and does not throw', async () => {
  window.history.replaceState(null, '', '/?view=design')
  const cyclic: Record<string, Process> = {
    ...processes,
    analysis: { ...processes.analysis, depends_on: ['metrics', 'input'] },
    input: { ...processes.input, depends_on: ['analysis'] },
  }
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes: cyclic, diagrams },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: {}, checks: {}, diagrams: {}, paths: [], unmapped: [], proposals: [],
      dispositions: {}, stack: {},
    }) }
    return { ok: true, json: async () => ({ path: 'docs/x.md', kind: 'process', source: '', hash: 'h' }) }
  }))
  render(<App />)
  await screen.findByRole('heading', { name: 'Pipeline' })
  expect(nodes()).toHaveLength(7)
  const cyclicEdges = [...document.querySelectorAll<SVGPathElement>('[data-cycle]')]
  expect(cyclicEdges.length).toBeGreaterThan(0)
  expect(cyclicEdges.every(edge => edge.dataset.cycle !== undefined)).toBe(true)
  // One arrow per depends_on entry, the closing edge included.
  expect([...document.querySelectorAll('[data-from]')])
    .toHaveLength(Object.values(cyclic).reduce((sum, process) => sum + (process.depends_on?.length ?? 0), 0))
})

test('pressing a pipeline node opens that process, the same path as its card', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  render(<App />)
  await screen.findByRole('heading', { name: 'Pipeline' })
  // A node carries the process name, not a private id.
  expect(top('modeling').textContent).toContain('Modeling')
  fireEvent.click(top('modeling'))
  expect(await screen.findByRole('heading', { level: 1, name: 'Modeling' })).toBeTruthy()
  expect(new URLSearchParams(window.location.search).get('id')).toBe('modeling')
  // Back to the library: the node just opened keeps the one accent edge, like a card.
  fireEvent.click(screen.getByRole('button', { name: '← Library' }))
  await screen.findByRole('heading', { name: 'Pipeline' })
  const selected = nodes().filter(node => node.dataset.selected !== undefined)
  expect(selected).toHaveLength(1)
  expect(selected[0].dataset.pipelineNode).toBe('modeling')
})

test('an affected process colours its node ochre and a review-needed one adds the badge', async () => {
  window.history.replaceState(null, '', '/?view=design')
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes, diagrams },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: { preprocessing: ['a'], analysis: ['b'] }, checks: {}, diagrams: {},
      paths: [], unmapped: [], proposals: [], dispositions: { analysis: 'Accepted' }, stack: {},
    }) }
    return { ok: true, json: async () => ({ path: 'docs/x.md', kind: 'process', source: '', hash: 'h' }) }
  }))
  render(<App />)
  await screen.findByRole('heading', { name: 'Pipeline' })
  await waitFor(() => expect(top('preprocessing').dataset.affected).toBe('true'))
  expect(top('preprocessing').dataset.review).toBe('true')
  expect(top('preprocessing').textContent).toContain('Review needed')
  // Accepted, so affected but not needing review: no badge.
  expect(top('analysis').dataset.affected).toBe('true')
  expect(top('analysis').dataset.review).toBeUndefined()
  expect(top('analysis').textContent).not.toContain('Review needed')
  expect(top('input').dataset.affected).toBeUndefined()
  expect(document.querySelectorAll('.pipeline-badge')).toHaveLength(1)
})
