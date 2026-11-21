// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createAgent } from '@ui-sdk/react/agent'
import { afterEach, expect, test, vi } from 'vitest'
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

// These tests work on the source, so they start the reading room in Edit mode;
// Read is the default (see the Read mode tests below).
function startInEditMode() { window.history.replaceState(null, '', '/?view=design&mode=edit') }

function mockRequests(stale = false) {
  const request = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === '/api/source' && options?.method === 'POST') {
      return { ok: !stale, json: async () => stale ? { error: 'Source changed. Reload before saving.' } : { hash: 'new' } }
    }
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: ['spec/v0.1.0'],
      manifest: { processes: { preprocessing: { owner: 'researcher', checks: ['check fit'] } }, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: { preprocessing: ['fit.py'] }, checks: { preprocessing: ['check fit'] },
      diagrams: {}, paths: ['fit.py'], unmapped: [], proposals: [], dispositions: {}, stack: {},
    }) }
    return { ok: true, json: async () => ({ path: 'docs/protocol.md', kind: 'protocol', source: '# Protocol', hash: 'original' }) }
  })
  vi.stubGlobal('fetch', request)
  return request
}

test('agent can discover review controls and stage an editable draft', async () => {
  startInEditMode()
  const request = mockRequests()
  render(<App />)
  await screen.findByLabelText('Design source')
  const entries = agent.snapshot().filter(entry => !entry.offPage && entry.component !== 'more')
  expect(entries.every(entry => entry.label)).toBe(true)
  expect(entries.map(entry => entry.label)).toEqual(expect.arrayContaining(['Design source', 'Compare from', 'View revision']))
  const result = await agent.act({
    steps: [{ ref: 'Design source', action: 'setValue', args: ['# Updated protocol'] }],
  })
  expect(result.ok, result.error?.message).toBe(true)
  expect(await screen.findByRole('heading', { name: 'Updated protocol' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Save source' }))
  await waitFor(() => expect(request.mock.calls.some(([url, options]) => url === '/api/source'
    && options?.headers && JSON.parse(options.body as string).expected === 'original')).toBe(true))
  expect((await screen.findByRole('status')).textContent).toContain('Source saved.')
})

test('restores an unsaved source draft after a reload', async () => {
  startInEditMode()
  mockRequests()
  const first = render(<App />)
  const editor = await screen.findByLabelText<HTMLTextAreaElement>('Design source')
  fireEvent.input(editor, { target: { value: '# Draft kept across reload' } })
  first.unmount()
  render(<App />)
  const again = await screen.findByLabelText<HTMLTextAreaElement>('Design source')
  await waitFor(() => expect(again.value).toBe('# Draft kept across reload'))
  expect(screen.getByText(/Unsaved edits restored/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Discard draft' }))
  await waitFor(() => expect(again.value).toBe('# Protocol'))
  expect(window.sessionStorage.getItem('source-draft:protocol')).toBeNull()
})

test('shows a stale save error and keeps the draft', async () => {
  startInEditMode()
  mockRequests(true)
  render(<App />)
  const editor = await screen.findByLabelText<HTMLTextAreaElement>('Design source')
  fireEvent.input(editor, { target: { value: '# Draft to preserve' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save source' }))
  expect((await screen.findByRole('alert')).textContent).toContain('Reload before saving')
  expect(editor.value).toBe('# Draft to preserve')
})

test('opens in Read mode with one h1 and the source title below it', async () => {
  window.history.replaceState(null, '', '/?view=design')
  mockRequests()
  render(<App />)
  expect(await screen.findByRole('heading', { level: 2, name: 'Protocol' })).toBeTruthy()
  expect(screen.queryByLabelText('Design source')).toBeNull()
  expect(screen.getByRole('radio', { name: 'Read' }).getAttribute('aria-checked')).toBe('true')
  const levels = screen.getAllByRole('heading').map(heading => Number(heading.tagName.slice(1)))
  expect(levels.filter(level => level === 1)).toHaveLength(1)
  expect(document.querySelectorAll('.document h1')).toHaveLength(0)
})

test('switches to Edit mode and keeps the choice in the URL', async () => {
  window.history.replaceState(null, '', '/?view=design&mode=read')
  mockRequests()
  render(<App />)
  await screen.findByRole('heading', { level: 2, name: 'Protocol' })
  fireEvent.click(screen.getByRole('radio', { name: 'Edit' }))
  expect(await screen.findByLabelText('Design source')).toBeTruthy()
  expect(new URLSearchParams(window.location.search).get('mode')).toBe('edit')
  fireEvent.click(screen.getByRole('radio', { name: 'Read' }))
  await waitFor(() => expect(screen.queryByLabelText('Design source')).toBeNull())
  expect(new URLSearchParams(window.location.search).get('mode')).toBe('read')
})
