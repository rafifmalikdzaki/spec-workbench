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
  cleanup(); vi.unstubAllGlobals(); window.sessionStorage.clear(); clearPreviews(); vi.doUnmock('mermaid')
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

// Both the library section and the card title render a heading; the library's
// own section is the one addressed here.
const pipeline = () => waitFor(() => {
  const found = document.querySelector<HTMLElement>('#library-pipeline')
  if (!found) throw new Error('The pipeline has not rendered yet')
  return found
})

type Reply = { ok: boolean; status?: number; json: () => Promise<unknown> }

// The page, with the export route answering from a stand-in for the file: the
// hash it holds, or a conflict when a write is attempted against another one.
function mockRequests(options: { menu?: typeof processes; file?: string | null; conflict?: boolean } = {}) {
  let file = options.file ?? null
  const request = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/pipeline/export') {
      if (init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as { mermaid: string; expected: string | null }
        if (options.conflict || body.expected !== file) {
          return { ok: false, status: 409, json: async () => ({
            error: 'The pipeline file changed. Reload before exporting.', current: file,
          }) } as Reply
        }
        file = 'sha-' + body.mermaid.length
        return { ok: true, status: 200, json: async () => ({ hash: file }) } as Reply
      }
      return { ok: true, status: 200, json: async () => ({ hash: file }) } as Reply
    }
    if (url === '/api/session') return { ok: true, status: 200, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes: options.menu ?? processes, diagrams },
    }) } as Reply
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: { preprocessing: ['docs/protocol.md'] }, checks: {}, diagrams: {},
      paths: [], unmapped: [], proposals: [], dispositions: {}, stack: {},
    }) }
    return { ok: true, status: 200, json: async () => ({ path: 'docs/design/preprocessing.md', kind: 'process', source: '# Preprocessing', hash: 'h' }) } as Reply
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
  await pipeline()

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
  // Each acyclic edge leaves the bottom of the upper dependency and enters the top of the lower child.
  for (const edge of edges) {
    const d = edge.getAttribute('d') ?? ''
    const nums = d.match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? []
    const [, startY, , c1Y, , c2Y, , endY] = nums
    expect(startY).toBeLessThan(endY)
    expect(c1Y).toBeGreaterThan(startY)
    expect(c2Y).toBeLessThan(endY)
  }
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
  await pipeline()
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
  await pipeline()
  // A node carries the process name, not a private id.
  expect(top('modeling').textContent).toContain('Modeling')
  fireEvent.click(top('modeling'))
  expect(await screen.findByRole('heading', { level: 1, name: 'Modeling' })).toBeTruthy()
  expect(new URLSearchParams(window.location.search).get('id')).toBe('modeling')
  // Back to the library: the node just opened keeps the one accent edge, like a card.
  fireEvent.click(screen.getByRole('button', { name: '← Library' }))
  await pipeline()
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
  await pipeline()
  await waitFor(() => expect(top('preprocessing').dataset.affected).toBe('true'))
  expect(top('preprocessing').dataset.review).toBe('true')
  // "Preprocessing" needs 142px, too narrow for a 93px badge beside it, so the
  // state is the single-letter badge and the title spells it out.
  expect(top('preprocessing').dataset.badge).toBe('short')
  expect(top('preprocessing').getAttribute('title')).toContain('Review needed')
  expect(top('preprocessing').textContent).toContain('!')
  // Accepted, so affected but not needing review: no badge.
  expect(top('analysis').dataset.affected).toBe('true')
  expect(top('analysis').dataset.review).toBeUndefined()
  expect(top('analysis').dataset.review).toBeUndefined()
  expect(top('input').dataset.affected).toBeUndefined()
  expect(document.querySelectorAll('.pipeline-badge')).toHaveLength(0)
})

// The dialog's buttons by their own text: inside a modal the accessible-name
// computation starts from the dialog's children, and these two carry no label.
const button = (dialog: HTMLElement, text: string) => {
  const found = [...dialog.querySelectorAll('button')].find(node => node.textContent === text)
  if (!found) throw new Error(`No ${text} button in the confirm`)
  return found
}

const exportPost = (request: ReturnType<typeof mockRequests>) => request.mock.calls
  .filter(([url, init]) => url === '/api/pipeline/export' && init?.method === 'POST')
  .map(([, init]) => JSON.parse(String(init?.body)) as { mermaid: string; expected: string | null })

async function confirmExport() {
  fireEvent.click(screen.getByRole('button', { name: 'Export pipeline' }))
  // The confirm is an alert dialog in the top layer: it names the file, its
  // contents, and what agreeing does before anything is written.
  const dialog = await waitFor(() => {
    const found = document.querySelector<HTMLElement>('[role="alertdialog"]')
    if (!found) throw new Error('The export confirm has not rendered yet')
    return found
  })
  expect(dialog.textContent).toContain('docs/design/pipeline.mmd')
  expect(dialog.textContent).toContain('7 nodes, one per process')
  expect(dialog.textContent).toContain('6 arrows, one per dependency')
  return dialog
}

test('export posts the hash it read and the flowchart of the graph, after a confirm that names the file', async () => {
  window.history.replaceState(null, '', '/?view=design')
  const request = mockRequests({ file: 'read-hash' })
  render(<App />)
  await pipeline()
  await waitFor(() => expect(request.mock.calls.some(([url]) => url === '/api/pipeline/export')).toBe(true))
  const dialog = await confirmExport()
  expect(exportPost(request)).toHaveLength(0)
  fireEvent.click(button(dialog, 'Export pipeline'))
  await waitFor(() => expect(exportPost(request)).toHaveLength(1))
  const [body] = exportPost(request)
  expect(body.expected).toBe('read-hash')
  // One node per process, one edge per depends_on entry, and the export is the
  // same graph the pipeline draws.
  const lines = body.mermaid.trim().split('\n')
  expect(lines[0]).toBe('flowchart TD')
  expect(lines.filter(line => /\w+\["/.test(line))).toHaveLength(7)
  expect(lines.filter(line => line.includes('-->'))).toHaveLength(6)
  for (const [id, process] of Object.entries(processes))
    for (const dependency of process.depends_on ?? []) expect(lines).toContain(`  ${id} --> ${dependency}`)
  expect(lines).toContain('  modeling --> preprocessing')
  expect(lines).toContain('  modeling --> loss')
  expect(lines).toContain('  modeling --> architecture')
  // The export says what it wrote, in a live region of its own (the filter count
  // is a live region too, hence the query by class).
  await waitFor(() => expect(document.querySelector('[role="status"].pipeline-notice')?.textContent)
    .toContain('docs/design/pipeline.mmd'))
})

test('a declined confirm writes nothing', async () => {
  window.history.replaceState(null, '', '/?view=design')
  const request = mockRequests()
  render(<App />)
  await pipeline()
  const dialog = await confirmExport()
  fireEvent.click(button(dialog, 'Cancel'))
  await waitFor(() => expect(document.querySelector('[role="alertdialog"]')).toBeNull())
  // Give a wrongly-fired request a turn to show up, then assert none did.
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(exportPost(request)).toHaveLength(0)
  expect(document.querySelector('.pipeline-notice')).toBeNull()
  expect(document.querySelector('.pipeline-error')).toBeNull()
})

test('a stale expected hash is shown as a conflict and is not retried', async () => {
  window.history.replaceState(null, '', '/?view=design')
  const request = mockRequests({ file: 'read-hash', conflict: true })
  render(<App />)
  await pipeline()
  const dialog = await confirmExport()
  fireEvent.click(button(dialog, 'Export pipeline'))
  const alert = await screen.findByRole('alert')
  expect(alert.textContent).toContain('docs/design/pipeline.mmd changed since this page read it')
  expect(alert.textContent).toContain('The file was not touched.')
  await new Promise(resolve => setTimeout(resolve, 40))
  // Exactly one attempt: a conflict is a stop, not a reason to try again.
  expect(exportPost(request)).toHaveLength(1)
})

test('affected subgraph toggle slices the pipeline to affected processes and shows critical path depth', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  render(<App />)
  await pipeline()
  expect(document.querySelector('.pipeline-summary')?.textContent).toContain('5-stage critical path')
  const toggle = await screen.findByRole('button', { name: 'Affected subgraph' })
  fireEvent.click(toggle)
  await waitFor(() => expect(nodes()).toHaveLength(1))
  expect(nodes()[0].dataset.pipelineNode).toBe('preprocessing')
  fireEvent.click(screen.getByRole('button', { name: 'Show full DAG' }))
  await waitFor(() => expect(nodes()).toHaveLength(7))
})
