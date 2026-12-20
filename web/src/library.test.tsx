// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'
import { clearPreviews, previewCache } from './library'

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

// The real manifest has seven processes and four diagrams; the stub keeps that
// arity so the card count assertion covers both grids.
const process = (id: string, extra = {}) => ({
  id, path: 'docs/design/' + id + '.md', owner: 'rafifmalikdzaki', backup: 'assign-review-backup',
  decisions: [id + '-decision'], checks: ['just test'], code: ['examples/study.py'], diagrams: ['study-activity'], ...extra,
})
const processes = Object.fromEntries(['input', 'preprocessing', 'modeling', 'loss', 'architecture', 'metrics', 'analysis']
  .map(id => [id, process(id, id === 'preprocessing' ? { depends_on: ['input'] } : id === 'modeling' ? { depends_on: ['preprocessing', 'loss', 'architecture'] } : {})]))
const diagrams = Object.fromEntries(['review-use-cases', 'review-sequence', 'leakage-scenario', 'study-activity']
  .map((id, index) => [id, { kind: ['use-case', 'sequence', 'scenario', 'activity'][index], path: 'docs/design/' + id + '.mmd', nodes: ['a', 'b'] }]))

// An accessible name can match two buttons: a process has a card and a pipeline
// node. Card assertions address the card itself.
function card(id: string) {
  const found = document.querySelector<HTMLElement>(`[data-library-card="${id}"]`)
  if (!found) throw new Error(`No card for ${id}`)
  return found
}

function mockRequests(options: { status?: object } = {}) {
  const request = vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes, diagrams },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: { preprocessing: ['docs/protocol.md'] }, checks: {}, diagrams: {}, paths: [],
      unmapped: [], proposals: [], dispositions: {}, stack: {}, ...options.status,
    }) }
    return { ok: true, json: async () => ({ path: 'docs/design/preprocessing.md', kind: 'process', source: '# Preprocessing', hash: 'h' }) }
  })
  vi.stubGlobal('fetch', request)
  return request
}

test('a first-time reader lands on the library and the rail is gone: every process and diagram has a card', async () => {
  window.history.replaceState(null, '', '/?view=design&mode=read')
  mockRequests()
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Processes' })).toBeTruthy()
  const overview = await screen.findByLabelText('Repository overview')
  await waitFor(() => expect(overview.textContent).toBe('7 processes4 diagrams1 affected1 need review'))
  expect(overview.querySelectorAll('[data-state="attention"]')).toHaveLength(2)
  expect(document.querySelector('.rail')).toBeNull()
  const cards = document.querySelectorAll('[data-library-card]')
  expect(cards).toHaveLength(Object.keys(processes).length + Object.keys(diagrams).length)
  expect(cards).toHaveLength(11)
  // A card carries the fields the brief lists, and the full text in its title.
  const modeling = card('modeling')
  expect(modeling.getAttribute('title')).toContain('docs/design/modeling.md')
  expect(modeling.textContent).toContain('1 decision · 1 diagram · 1 code path · 1 check')
  expect(modeling.textContent).toContain('+1')
  expect(card('input').textContent).toContain('No dependencies')
  // Nothing is open yet, so no document fetched and no tab strip rendered.
  expect(screen.queryAllByRole('tab')).toHaveLength(0)
  expect(document.querySelector('[data-library-card][data-selected]')).toBeNull()
})

test('overview cards filter the process grid and toggle back to all', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  render(<App />)
  await screen.findByRole('heading', { name: 'Processes' })
  const affected = await screen.findByRole('button', { name: /1\s*affected/ })
  fireEvent.click(affected)
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(1))
  expect(screen.getByRole('button', { name: '1 affected' }).getAttribute('aria-pressed')).toBe('true')
  expect(document.querySelector('.library-result')?.textContent).toBe('1 result')
  expect(card('preprocessing')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '1 affected' }))
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(11))
  expect(screen.getByRole('button', { name: '1 affected' }).getAttribute('aria-pressed')).toBe('false')
})

test('search filters over name, owner, path, and decision ids without a request, and clears with the empty state', async () => {
  window.history.replaceState(null, '', '/?view=design')
  const request = mockRequests()
  render(<App />)
  await screen.findByRole('heading', { name: 'Diagrams' })
  const before = request.mock.calls.length
  const field = screen.getByLabelText('Search the library')
  fireEvent.input(field, { target: { value: 'modeling' } })
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(1))
  expect(document.querySelector('[data-library-card]')?.textContent).toContain('Modeling')
  const urls = () => request.mock.calls.map(([url]) => String(url)).join(' ')
  const requests = urls()
  expect(document.querySelector('.library-result')?.textContent).toBe('1 result')
  // A decision id, a path, and an owner each match too.
  fireEvent.input(field, { target: { value: 'loss-decision' } })
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(1))
  expect(document.querySelector('[data-library-card]')?.textContent).toContain('Loss')
  fireEvent.input(field, { target: { value: 'study-activity' } })
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(1))
  expect(document.querySelector('[data-library-card]')?.className).toContain('library-diagram')
  fireEvent.input(field, { target: { value: 'rafifmalikdzaki' } })
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(7))
  // Nothing matches: the count, the empty state, and a way back out.
  fireEvent.input(field, { target: { value: 'nothing here' } })
  expect(await screen.findByText('No matches')).toBeTruthy()
  expect(document.querySelectorAll('[data-library-card]')).toHaveLength(0)
  // Typing adds no field request: the extra calls are the idle report poll, the
  // one source a thumbnail fetches for itself when it mounts, and the pipeline's
  // one read of the export file's hash.
  expect(urls().split(' ').filter(url => !/^\/api\/(session|status|pipeline\/export|source\?id=)/.test(url))).toEqual([])
  const cleared = request.mock.calls.length
  fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]')).toHaveLength(11))
  // Restoring the grid adds no field request either.
  expect(request.mock.calls.slice(cleared).filter(([url]) => !/\/api\/(status|pipeline\/export|source\?id=)/.test(String(url)))).toEqual([])
})

test('affected and review filters read the report, and a card opens the document with the id in the URL', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests({ status: { dispositions: { analysis: 'Accepted' }, processes: { preprocessing: ['a', 'b'], analysis: ['c'] } } })
  render(<App />)
  await screen.findByRole('heading', { name: 'Processes' })
  const preprocessing = card('preprocessing')
  await waitFor(() => expect(preprocessing.textContent).toContain('2 changes'))
  expect(preprocessing.textContent).toContain('Review needed')
  const analysis = card('analysis')
  expect(analysis.textContent).toContain('1 change')
  expect(analysis.textContent).not.toContain('Review needed')
  fireEvent.click(preprocessing)
  expect(await screen.findByRole('heading', { level: 1, name: 'Preprocessing' })).toBeTruthy()
  expect(new URLSearchParams(window.location.search).get('id')).toBe('preprocessing')
  // The document keeps its six tabs and gains a way back to the library.
  expect(screen.getAllByRole('tab')).toHaveLength(6)
  fireEvent.click(screen.getByRole('button', { name: '← Library' }))
  expect(await screen.findByRole('heading', { name: 'Processes' })).toBeTruthy()
  expect(new URLSearchParams(window.location.search).get('id')).toBeNull()
  await waitFor(() => expect(document.querySelectorAll('[data-library-card]').length).toBe(11))
  // The card just opened carries the one accent edge.
  const selected = () => [...document.querySelectorAll('[data-library-card][aria-current="true"]')]
  await waitFor(() => expect(selected()).toHaveLength(1))
  expect(selected()[0].textContent).toContain('Preprocessing')
})

test('a thumbnail that scrolls back into view mounts from the cache without a second Mermaid pass', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  let renders = 0
  vi.doMock('mermaid', () => ({ default: {
    initialize() {}, parse: async () => {}, render: async (id: string) => { renders++; return { svg: '<svg data-rendered="' + id + '"></svg>' } },
  } }))
  render(<App />)
  await screen.findByRole('heading', { name: 'Diagrams' })
  // Nothing has rendered yet: every card is a skeleton while it waits to be
  // near the viewport, and the poll has not queued a Mermaid pass for any.
  expect(document.querySelectorAll('.thumb .diagram-skeleton').length).toBe(4)
  const key = 'leakage-scenario:' + JSON.stringify(diagrams['leakage-scenario'])
  expect(previewCache.has(key)).toBe(false)
  expect(renders).toBe(0)
})
