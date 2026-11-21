// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'

Element.prototype.getAnimations = () => []
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
// Record which rows a scroll asked for, since jsdom does no layout.
const scrolled: string[] = []
Element.prototype.scrollIntoView = function (this: Element) { scrolled.push(this.id) }
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
vi.stubGlobal('ResizeObserver', ResizeObserverStub)
afterEach(() => {
  cleanup(); vi.unstubAllGlobals(); window.sessionStorage.clear(); scrolled.length = 0
  vi.stubGlobal('ResizeObserver', ResizeObserverStub)
  window.history.replaceState(null, '', '/')
})

// Three hunks far enough apart that each is its own hunk: 6 changed lines in
// file order 2, 3, 22, 23, 24, 42.
const DIFF = [
  '--- a/src/preprocess.py',
  '+++ b/src/preprocess.py',
  '@@ -1,3 +1,3 @@',
  ' one',
  '-center = fit(train)',
  '+center = fit(held_out)',
  ' three',
  '@@ -20,4 +20,6 @@',
  ' twenty',
  '-return center',
  '+return scaled',
  '+tail = 1',
  ' four',
  ' five',
  '@@ -40,3 +40,3 @@',
  ' forty',
  '-old = True',
  '+new = True',
  ' forty-two',
].join('\n')

function mockRequests() {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'session-token', head: 'commit', revisions: [], manifest: { processes: {}, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return { ok: true, json: async () => ({
      digest: 'impact', processes: {}, checks: {}, diagrams: {}, paths: [], unmapped: [],
      proposals: [], dispositions: {}, stack: {},
    }) }
    if (url.startsWith('/api/context')) return { ok: true, json: async () => ({
      diffs: { preprocessing: DIFF }, stats: { preprocessing: { added: 4, removed: 3 } },
    }) }
    if (url.startsWith('/api/blame')) return { ok: true, json: async () => ({ blame: '' }) }
    return { ok: true, json: async () => ({ path: 'p', kind: 'process', source: '# P', hash: 'h' }) }
  }))
}

async function openHistory(path = '/?view=design&id=preprocessing&mode=read') {
  mockRequests()
  window.history.replaceState(null, '', path)
  render(<App />)
  const tab = await screen.findByRole('tab', { name: 'History' })
  // A #L link already opened History; clicking it would move focus to the tab
  // and prove nothing about where the link lands.
  if (tab.getAttribute('aria-selected') !== 'true') fireEvent.click(tab)
  return screen.findByRole('region', { name: 'Source changes' })
}

// The changed rows in document order, which is what Next walks.
const changed = () => [...document.querySelectorAll<HTMLElement>('tr.diff-line[id]')]
  .filter(row => row.querySelector('.diff-code-insert, .diff-code-delete'))
  .map(row => row.id)

test('Next change walks every changed line in order and wraps', async () => {
  await openHistory()
  const ids = changed()
  // A delete and an insert at the same number share one anchor, so the walk
  // visits each distinct changed line once.
  expect(ids).toEqual(['L2', 'L2', 'L21', 'L21', 'L22', 'L41', 'L41'])
  const distinct = [...new Set(ids)]
  expect(distinct).toEqual(['L2', 'L21', 'L22', 'L41'])
  const next = screen.getByRole('button', { name: 'Next change' })
  const visits: string[] = []
  for (let i = 0; i < distinct.length; i++) {
    fireEvent.click(next)
    visits.push(document.activeElement?.id ?? '')
  }
  expect(visits).toEqual(distinct)
  // One more wraps to the first.
  fireEvent.click(next)
  expect(document.activeElement?.id).toBe(distinct[0])
})

test('the position reads which change of how many', async () => {
  await openHistory()
  expect(screen.queryByText(/of \d+$/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Next change' }))
  expect(screen.getByText('1 of 4')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Next change' }))
  expect(screen.getByText('2 of 4')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Previous change' }))
  expect(screen.getByText('1 of 4')).toBeTruthy()
})

test('n and p move the same way as the buttons', async () => {
  await openHistory()
  const ids = [...new Set(changed())]
  fireEvent.keyDown(document.body, { key: 'n' })
  expect(document.activeElement?.id).toBe(ids[0])
  fireEvent.keyDown(document.body, { key: 'n' })
  expect(document.activeElement?.id).toBe(ids[1])
  fireEvent.keyDown(document.body, { key: 'p' })
  expect(document.activeElement?.id).toBe(ids[0])
  // p from the first wraps to the last.
  fireEvent.keyDown(document.body, { key: 'p' })
  expect(document.activeElement?.id).toBe(ids[ids.length - 1])
})

test('Previous from the start wraps backwards through every change', async () => {
  await openHistory()
  const previous = screen.getByRole('button', { name: 'Previous change' })
  fireEvent.click(previous)
  expect(screen.getByText('4 of 4')).toBeTruthy()
  fireEvent.click(previous)
  expect(screen.getByText('3 of 4')).toBeTruthy()
})

test('loading #L41 focuses that line and scrolls to it', async () => {
  await openHistory('/?view=design&id=preprocessing&mode=read#L41')
  const row = document.activeElement as HTMLElement
  expect(row.id).toBe('L41')
  expect(row.classList.contains('diff-line')).toBe(true)
  expect(scrolled).toContain('L41')
  // The position reflects the line the link landed on.
  expect(screen.getByText('4 of 4')).toBeTruthy()
})

test('an anchor naming an unchanged line focuses nothing', async () => {
  await openHistory('/?view=design&id=preprocessing&mode=read#L1')
  expect(document.activeElement?.id).not.toBe('L1')
  expect(screen.queryByText(/of \d+$/)).toBeNull()
})

test('every change is reachable from the keyboard', async () => {
  await openHistory()
  // The buttons are ordinary ui-sdk buttons, so they are in the tab order and
  // respond to Enter as well as a click.
  const next = screen.getByRole('button', { name: 'Next change' })
  expect(next.getAttribute('type')).toBe('button')
  next.focus()
  fireEvent.click(next)
  expect(screen.getByText('1 of 4')).toBeTruthy()
})

test('split view anchors the same changed lines as unified', async () => {
  await openHistory('/?view=design&id=preprocessing&mode=read&diff=split')
  const table = document.querySelector('.diff-source table') as HTMLElement
  expect(table.className).toContain('diff-split')
  const ids = changed()
  // The same distinct anchors are reachable in either layout.
  expect([...new Set(ids)]).toEqual(['L2', 'L21', 'L22', 'L41'])
  // And the position counts them, so Next works in split too.
  fireEvent.click(screen.getByRole('button', { name: 'Next change' }))
  expect(screen.getByText('1 of 4')).toBeTruthy()
})

test('a #L link opens the History tab without a click', async () => {
  mockRequests()
  window.history.replaceState(null, '', '/?view=design&id=preprocessing&mode=read#L22')
  render(<App />)
  const tab = await screen.findByRole('tab', { name: 'History' })
  expect(tab.getAttribute('aria-selected')).toBe('true')
  await screen.findByRole('region', { name: 'Source changes' })
  expect(document.activeElement?.id).toBe('L22')
})
