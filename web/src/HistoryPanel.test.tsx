// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { createAgent } from '@ui-sdk/react/agent'
import { App } from './App'

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
vi.stubGlobal('ResizeObserver', ResizeObserverStub)
const agent = createAgent()
afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); window.sessionStorage.clear()
  vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  window.history.replaceState(null, '', '/')
})

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/
const SHARED = 'a'.repeat(40)
const LATER = 'b'.repeat(40)

function blameLine(sha: string, name: string, email: string, final: number, size?: number) {
  return [
    `${sha} ${final} ${final}${size ? ' ' + size : ''}`, `author ${name}`, `author-mail <${email}>`,
    'author-time 1795251877', 'author-tz +0700', `committer ${name}`, `committer-mail <${email}>`,
    'committer-time 1795251877', 'committer-tz +0700', 'summary Bootstrap research design workbench',
    'boundary', 'filename design.yaml', '\tauthorship 100', `\tdesign_lead: line ${final}`,
  ].join('\n')
}

// Twelve consecutive lines from one commit, then one line from a second commit.
const PORCELAIN = [
  ...Array.from({ length: 12 }, (_, index) => blameLine(SHARED, 'Dzaki Malik', 'malikdzaki16@gmail.example', index + 1)),
  blameLine(LATER, 'Review Researcher', 'reviewer@research-lab.example', 13, 1),
].join('\n')

function mockRequests({ blame = PORCELAIN, fail = false } = {}) {
  const request = vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: ['spec/v0.1.0'],
      manifest: { processes: {}, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: {}, checks: {}, diagrams: {}, paths: [], unmapped: [],
      proposals: [], dispositions: {}, stack: {},
    }) }
    if (url.startsWith('/api/context')) return { ok: true, json: async () => ({ diffs: {} }) }
    if (url.startsWith('/api/blame')) {
      if (fail) return { ok: false, json: async () => ({ error: 'Unknown revision' }) }
      return { ok: true, json: async () => ({ blame }) }
    }
    return { ok: true, json: async () => ({ path: 'design.yaml', kind: 'protocol', source: '# Protocol', hash: 'original' }) }
  })
  vi.stubGlobal('fetch', request)
  return request
}

async function openHistory() {
  // The reading room lands on the library without an id; History lives in a document.
  window.history.replaceState(null, '', '/?view=design&id=protocol&mode=read')
  render(<App />)
  const tab = await screen.findByRole('tab', { name: 'History' })
  fireEvent.click(tab)
  await screen.findByRole('heading', { name: 'Git blame' })
}

test('History renders no address from the blame porcelain, open or collapsed', async () => {
  mockRequests()
  await openHistory()
  await screen.findAllByRole('row')
  expect(document.body.textContent).not.toMatch(EMAIL)
  expect(document.body.innerHTML).not.toMatch(EMAIL)
  fireEvent.click(screen.getByRole('button', { name: 'Raw git blame' }))
  const raw = await screen.findByText(/author-mail/)
  expect(raw.textContent).toContain('author-mail [email removed]')
  expect(raw.textContent).not.toMatch(EMAIL)
  expect(document.body.innerHTML).not.toMatch(EMAIL)
})

test('History collapses a run of lines from one commit into a single row', async () => {
  mockRequests()
  await openHistory()
  await screen.findAllByRole('row')
  const rows = screen.getAllByRole('row').slice(1).map(row =>
    [...row.querySelectorAll('th, td')].map(cell => cell.textContent))
  expect(rows).toEqual([
    ['1–12', SHARED.slice(0, 7), 'Dzaki Malik', new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(1795251877000))],
    ['13', LATER.slice(0, 7), 'Review Researcher', new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(new Date(1795251877000))],
  ])
  expect(screen.getAllByText(SHARED.slice(0, 7))).toHaveLength(1)
})

test('History explains an empty blame instead of showing a dash', async () => {
  mockRequests({ blame: '' })
  await openHistory()
  expect(await screen.findByText(/no committed line yet/i)).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Raw git blame' })).toBeNull()
  expect(screen.queryByText('—')).toBeNull()
})

test('History explains a failed blame request', async () => {
  mockRequests({ fail: true })
  await openHistory()
  expect(await screen.findByText(/blame for this revision could not be read/i)).toBeTruthy()
  expect(screen.queryByRole('table')).toBeNull()
})

test('agent reaches the raw blame without reading an address', async () => {
  mockRequests()
  await openHistory()
  await screen.findAllByRole('row')
  const labels = agent.snapshot().filter(entry => !entry.offPage).map(entry => entry.label ?? '')
  expect(labels.join('\n')).not.toMatch(EMAIL)
})
