// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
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

// These tests work on the source, so they start a document in Edit mode; the
// reading room itself lands on the library without an id (see the library tests
// in library.test.tsx).
function startInEditMode() { window.history.replaceState(null, '', '/?view=design&id=protocol&mode=edit') }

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

test('the active tab is written to the URL and restored on reload', async () => {
  window.history.replaceState(null, '', '/?view=design&id=protocol')
  mockRequests()
  const first = render(<App />)
  await screen.findByRole('heading', { level: 2, name: 'Protocol' })
  fireEvent.click(screen.getByRole('tab', { name: 'Impact' }))
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('tab')).toBe('impact'))
  first.unmount()
  render(<App />)
  expect((await screen.findByRole('tab', { name: 'Impact' })).getAttribute('aria-selected')).toBe('true')
  fireEvent.click(screen.getByRole('tab', { name: 'Design' }))
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('tab')).toBeNull())
})

test('Ctrl+S saves an active draft and the leave guard blocks navigation while dirty', async () => {
  startInEditMode()
  const request = mockRequests()
  const guard = { current: null as (() => boolean) | null }
  render(<App leaveGuard={guard} />)
  const editor = await screen.findByLabelText<HTMLTextAreaElement>('Design source')
  expect(guard.current?.()).toBe(true)
  fireEvent.input(editor, { target: { value: '# Draft saved by shortcut' } })
  let allowed = true
  act(() => { allowed = guard.current?.() ?? true })
  expect(allowed).toBe(false)
  expect(screen.getByRole('alert').textContent).toContain('Save the draft')
  fireEvent.keyDown(window, { key: 's', ctrlKey: true })
  await waitFor(() => expect(request.mock.calls.some(([url, options]) => url === '/api/source'
    && options?.method === 'POST')).toBe(true))
  expect((await screen.findByRole('status')).textContent).toContain('Source saved.')
  await waitFor(() => expect(guard.current?.()).toBe(true))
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
  window.history.replaceState(null, '', '/?view=design&id=protocol')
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
  window.history.replaceState(null, '', '/?view=design&id=protocol&mode=read')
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

// The checkpoint dialog is the approval step: it must name the tag it writes
// and the commit it approves before the confirm can be pressed.
// The dialog is a top-layer popover, which jsdom cannot hit-test, so this reads
// its rendered content by its stable role attribute instead of by accessibility.
function openCheckpointDialog(): HTMLElement {
  fireEvent.click(screen.getByRole('button', { name: 'Approve checkpoint' }))
  const dialog = document.querySelector<HTMLElement>('[role="dialog"]')
  if (!dialog) throw new Error('The checkpoint dialog did not render')
  return dialog
}

test('checkpoint dialog names the version and the approving commit before confirming', async () => {
  window.history.replaceState(null, '', '/?view=design&id=protocol')
  const request = mockRequests()
  render(<App />)
  await screen.findByRole('heading', { level: 2, name: 'Protocol' })
  const dialog = openCheckpointDialog()
  expect(dialog.textContent).toContain('annotated Git tag')
  expect(dialog.textContent).toContain('cannot re-point')
  // The commit being approved is named, not summarised.
  expect(dialog.querySelector('code')?.textContent).toBe('commit')
  const version = dialog.querySelector('input')!
  expect(version.getAttribute('aria-label') ?? dialog.textContent).toContain('Checkpoint version')
  const confirmButton = () => [...dialog.querySelectorAll('button')]
    .find(button => button.textContent?.startsWith('Create checkpoint'))!
  expect(confirmButton().hasAttribute('disabled')).toBe(true)
  fireEvent.input(version, { target: { value: 'v0.2.0' } })
  const confirm = confirmButton()
  expect(confirm.textContent).toBe('Create checkpoint v0.2.0')
  expect(confirm.hasAttribute('disabled')).toBe(false)
  fireEvent.click(confirm)
  await waitFor(() => expect(request.mock.calls.some(([url]) => url === '/api/checkpoint')).toBe(true))
  const call = request.mock.calls.find(([url]) => url === '/api/checkpoint')!
  expect(JSON.parse(String(call[1]?.body))).toEqual({ version: 'v0.2.0', commit: 'commit' })
})

test('checkpoint confirm stays disabled for a malformed or already-taken version', async () => {
  window.history.replaceState(null, '', '/?view=design&id=protocol')
  mockRequests()
  render(<App />)
  await screen.findByRole('heading', { level: 2, name: 'Protocol' })
  const dialog = openCheckpointDialog()
  const input = dialog.querySelector('input')!
  const confirmButton = () => [...dialog.querySelectorAll('button')]
    .find(button => button.textContent?.startsWith('Create checkpoint'))!
  fireEvent.input(input, { target: { value: '0.2.0' } })
  expect(confirmButton().hasAttribute('disabled')).toBe(true)
  expect(dialog.textContent).toContain('Use a version such as v0.1.0.')
  fireEvent.input(input, { target: { value: 'v0.1.0' } })
  expect(confirmButton().hasAttribute('disabled')).toBe(true)
  expect(dialog.querySelector('[role="alert"]')?.textContent).toContain('spec/v0.1.0 already pins this commit')
})

test('evidence tab renders multi-run experiment comparison matrix and traces tab renders trace summary and diff', async () => {
  window.history.replaceState(null, '', '/?view=design&id=protocol')
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [],
      manifest: { processes: { preprocessing: { owner: 'researcher', checks: [] } }, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'imp-2', processes: {}, checks: {}, diagrams: {}, paths: [], unmapped: [],
      proposals: [], dispositions: {}, stack: {},
    }) }
    if (url === '/api/evidence') return { ok: true, json: async () => ([
      {
        id: 'candidate-2', provider: 'json', classification: 'measured', status: 'finished', source: null,
        fetched_at: '2026-11-22T10:00:00Z', metrics: { c_index: 0.84 }, parameters: { l2: 0.1 }, provenance: {}, environment: {},
      },
      {
        id: 'baseline-1', provider: 'json', classification: 'synthetic', status: 'finished', source: null,
        fetched_at: '2026-11-22T09:00:00Z', metrics: { c_index: 0.78 }, parameters: { l2: 0.5 }, provenance: {}, environment: {},
      },
    ]) }
    if (url === '/api/traces') return { ok: true, json: async () => ([
      {
        id: 'trace-beta-2222', impact: 'imp-2',
        spans: [{
          id: 's1', parent: null, name: 'Export context', kind: 'handoff', status: 'ok',
          started_at: '2026-11-22T10:00:00Z', duration_ms: 40, error_type: null, links: ['preprocessing'],
          metrics: { tokens_in: 120 }, attributes: { model: 'verifier' },
        }],
      },
      {
        id: 'trace-alpha-1111', impact: 'imp-1',
        spans: [{
          id: 's1', parent: null, name: 'Export context', kind: 'handoff', status: 'ok',
          started_at: '2026-11-22T09:00:00Z', duration_ms: 25, error_type: null, links: ['preprocessing'],
        }],
      },
    ]) }
    return { ok: true, json: async () => ({ path: 'docs/protocol.md', kind: 'protocol', source: '# Protocol', hash: 'h' }) }
  }))
  render(<App />)
  await screen.findByRole('heading', { level: 2, name: 'Protocol' })
  fireEvent.click(screen.getByRole('tab', { name: 'Evidence' }))
  const matrix = await screen.findByRole('region', { name: 'Experiment comparison' })
  expect(matrix.textContent).toContain('Experiment comparison (2 runs)')
  expect(matrix.textContent).toContain('0.84 (+0.06)')

  fireEvent.click(screen.getByRole('tab', { name: 'Traces' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Open trace trace-be' }))
  expect(document.querySelector('.trace-summary')?.textContent).toContain('1 span · 40 ms total · tokens_in: 120')
  const comp = await screen.findByRole('region', { name: 'Trace comparison' })
  expect(comp.textContent).toContain('+15 ms')
})
