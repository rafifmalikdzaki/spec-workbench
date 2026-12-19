// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
vi.stubGlobal('ResizeObserver', ResizeObserverStub)
afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); window.sessionStorage.clear()
  vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  window.history.replaceState(null, '', '/')
})

// A fixture diff with two hunks and a word-level edit on line 2, so the
// intra-line marks have something real to mark.
const DIFF = [
  '--- a/src/preprocess.py',
  '+++ b/src/preprocess.py',
  '@@ -1,3 +1,3 @@',
  ' import numpy as np',
  '-center = fit(train)',
  '+center = fit(held_out)',
  ' np.save(center)',
  '@@ -20,3 +20,4 @@',
  ' def run():',
  '-    return center',
  '+    scaled = center / 2',
  '+    return scaled',
  ' ',
].join('\n')

const STATS = { added: 3, removed: 2 }
const BY_PATH = { preprocessing: STATS }

function mockRequests({ diff = DIFF, stats = BY_PATH }: {
  diff?: string
  stats?: Record<string, { added: number; removed: number }>
} = {}) {
  const request = vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: ['spec/v0.1.0'], manifest: { processes: {}, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: {}, checks: {}, diagrams: {}, paths: [], unmapped: [],
      proposals: [], dispositions: {}, stack: {},
    }) }
    if (url.startsWith('/api/history')) return { ok: true, json: async () => ({
      diff,
      stats: stats?.preprocessing,
    }) }
    if (url.startsWith('/api/blame')) return { ok: true, json: async () => ({ blame: '' }) }
    return { ok: true, json: async () => ({ path: 'docs/design/preprocessing.md', kind: 'process', source: '# Preprocessing', hash: 'original' }) }
  })
  vi.stubGlobal('fetch', request)
  return request
}

async function openHistory(path = '/?view=design&id=preprocessing&mode=read') {
  window.history.replaceState(null, '', path)
  render(<App />)
  fireEvent.click(await screen.findByRole('tab', { name: 'History' }))
  return screen.findByRole('region', { name: 'Source changes' })
}

test('the comparison renders diff rows instead of a preformatted blob', async () => {
  mockRequests()
  const region = await openHistory()
  const rows = [...region.querySelectorAll('tr.diff-line')]
  // Hunk 1 has 4 rows and hunk 2 has 5: one row per line in the diff, no more.
  expect(rows).toHaveLength(9)
  expect(region.textContent).toContain('center = fit(held_out)')
  // The raw <pre> diff is gone.
  expect(screen.queryByText(/^--- a\/src\/preprocess\.py/)).toBeNull()
})

test('a changed line carries a word-level mark on only the edited text', async () => {
  mockRequests()
  const region = await openHistory()
  const rows = [...region.querySelectorAll('tr.diff-line')]
  const changed = rows.filter(row => !row.querySelector('.diff-code-normal'))
  // Every changed row is marked; no unchanged context row ever is.
  expect(changed).toHaveLength(5)
  expect(changed.every(row => row.querySelector('.diff-code-edit'))).toBe(true)
  const context = rows.filter(row => row.querySelector('.diff-code-normal'))
  expect(context.every(row => !row.querySelector('.diff-code-edit'))).toBe(true)
  // The word that differs is inside the mark; the common prefix is outside it.
  const insert = region.querySelector('.diff-code-insert') as HTMLElement
  expect(insert.querySelector('.diff-code-edit')?.textContent).toBe('held_out')
  expect(insert.innerHTML).toContain('center = fit(<span class="diff-code-edit">held_out</span>)')
})

test('the chips beside the file show the counts the server sent', async () => {
  mockRequests()
  await openHistory()
  const added = await screen.findByText('+' + STATS.added)
  const removed = screen.getByText('−' + STATS.removed)
  expect(added.getAttribute('data-diff')).toBe('added')
  expect(removed.getAttribute('data-diff')).toBe('removed')
})

test('the hunk count reported matches the hunks in the diff', async () => {
  mockRequests()
  await openHistory()
  expect(await screen.findByText('2 hunks · 5 changed lines')).toBeTruthy()
})

test('choosing Split changes the layout and writes the choice into the URL', async () => {
  mockRequests()
  const region = await openHistory()
  expect(region.querySelector('table.diff-unified')).toBeTruthy()
  fireEvent.click(screen.getByRole('radio', { name: 'Split' }))
  const split = await screen.findByRole('region', { name: 'Source changes' })
  expect(split.querySelector('table.diff-split')).toBeTruthy()
  expect(new URL(window.location.href).searchParams.get('diff')).toBe('split')
})

test('a reload on ?diff=split renders split without switching again', async () => {
  mockRequests()
  const region = await openHistory('/?view=design&id=preprocessing&mode=read&diff=split')
  expect(region.querySelector('table.diff-split')).toBeTruthy()
  const control = screen.getByRole('radio', { name: 'Split' })
  expect(control.getAttribute('aria-checked')).toBe('true')
})

test('the empty comparison keeps its message and shows no diff table', async () => {
  mockRequests({ diff: '', stats: {} })
  window.history.replaceState(null, '', '/?view=design&id=preprocessing&mode=read')
  render(<App />)
  fireEvent.click(await screen.findByRole('tab', { name: 'History' }))
  expect(await screen.findByText('No source changes in this comparison.')).toBeTruthy()
  expect(document.querySelector('table.diff')).toBeNull()
})

test('the toggle is labelled so its choice is announced', async () => {
  mockRequests()
  const region = await openHistory()
  const group = screen.getByRole('radiogroup', { name: 'Diff layout' })
  expect(within(group).getByRole('radio', { name: 'Unified' })).toBeTruthy()
  expect(within(group).getByRole('radio', { name: 'Split' })).toBeTruthy()
  expect(region.getAttribute('aria-label')).toBe('Source changes')
})

// A file of 30 lines with one edit at 15: the server sends 3 lines of context
// each side, so lines 12-18 are drawn (eight rows: one delete, one insert, and
// six context lines) and nothing above 12 or below 18 is.
const LONG = [
  '--- a/src/preprocess.py',
  '+++ b/src/preprocess.py',
  '@@ -12,7 +12,7 @@',
  ' line 12',
  ' line 13',
  ' line 14',
  '-line 15',
  '+line fifteen',
  ' line 16',
  ' line 17',
  ' line 18',
].join('\n')

test('the diff draws three lines of context and names the rest as hidden', async () => {
  mockRequests({ diff: LONG })
  const region = await openHistory()
  const rendered = [...region.querySelectorAll('tr.diff-line')].map(row => row.textContent)
  // The context lines either side of the edit are present.
  expect(rendered.some(text => text?.endsWith('line 14'))).toBe(true)
  expect(rendered.some(text => text?.endsWith('line 16'))).toBe(true)
  // Line 11 and line 19 are outside the three-line window and are not drawn.
  expect(rendered.some(text => text?.endsWith('line 11'))).toBe(false)
  expect(rendered.some(text => text?.endsWith('line 19'))).toBe(false)
  // The 11 lines above the hunk are named as hidden.
  expect(region.textContent).toContain('11 unchanged lines hidden')
})

test('a hunk folds to its control and opens again', async () => {
  mockRequests({ diff: LONG })
  const region = await openHistory()
  expect(region.querySelectorAll('tr.diff-line')).toHaveLength(8)
  const hide = await screen.findByRole('button', { name: 'Hide lines 12–18' })
  expect(hide.getAttribute('aria-expanded')).toBe('true')
  fireEvent.click(hide)
  expect(region.querySelectorAll('tr.diff-line')).toHaveLength(0)
  const show = screen.getByRole('button', { name: /Show lines 12–18/ })
  expect(show.getAttribute('aria-expanded')).toBe('false')
  expect(show.textContent).toContain('2 changed')
  fireEvent.click(show)
  expect(region.querySelectorAll('tr.diff-line')).toHaveLength(8)
})
