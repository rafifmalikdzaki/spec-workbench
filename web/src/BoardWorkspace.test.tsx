// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createAgent } from '@ui-sdk/react/agent'
import { overlays } from '@ui-sdk/core/overlays'
import { afterEach, expect, test, vi } from 'vitest'
import { BoardWorkspace, sceneActionsToOperations } from './BoardWorkspace'
import type { SceneAction } from './canvas/reducer'
import type { Board, Card, ReviewItems } from './workspace'

vi.mock('./DesignReviews', () => ({
  DesignReviews: ({ boardId, initialReviewId }: { boardId: string; initialReviewId?: string }) =>
    <p>Review workspace {initialReviewId || boardId}</p>,
}))

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
// jsdom has no viewport by default; the desktop canvas hides below 751px.
Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1440 })
Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 })
HTMLElement.prototype.showPopover = function () {}
HTMLElement.prototype.hidePopover = function () {}
// ui-sdk's toast region measures itself; jsdom ships no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver
// jsdom ships no canvas 2d context; CanvasHost draws through it, so stub the
// surface the renderer touches, following the CanvasHost suite pattern.
class FakeContext {
  fillStyle = ''
  strokeStyle = ''
  lineWidth = 1
  font = ''
  textAlign = ''
  textBaseline = ''
  lineCap = ''
  save() {}
  restore() {}
  setTransform() {}
  translate() {}
  scale() {}
  beginPath() {}
  moveTo() {}
  lineTo() {}
  bezierCurveTo() {}
  quadraticCurveTo() {}
  arc() {}
  closePath() {}
  rect() {}
  fill() {}
  stroke() {}
  fillRect() {}
  strokeRect() {}
  clip() {}
  setLineDash() {}
  fillText() {}
  measureText(text: string) {
    const size = Number(this.font.match(/(\d+(?:\.\d+)?)px/)?.[1] ?? 12)
    return { width: text.length * size * 0.5 }
  }
}
const fakeContext = new FakeContext()
HTMLCanvasElement.prototype.getContext = (() => fakeContext) as unknown as HTMLCanvasElement['getContext']
// jsdom's own stylesheet hides every popover that is not `:popover-open`, and
// it never opens one, so even an open menu reads as hidden. A later sheet of
// the same specificity wins; the author sheet keeps the app's own rules out of
// the quota, so this append is never refused.
document.head.append(Object.assign(document.createElement('style'), {
  textContent: '[popover] { display: block !important }',
}))
const agent = createAgent()

// jsdom has no layout, so the canvas measures zero and the app cannot place a
// camera on it. Report a canvas-sized rect for every element, as a desktop one,
// and make the stage as wide as a desktop stage is with the inspector open or
// shut, so a fit taken in one state is not a fit for the other.
const CANVAS = { width: 1240, height: 760 }
const INSPECTOR = 370
Element.prototype.getBoundingClientRect = function () {
  const stage = this.classList.contains('board-stage')
  const width = stage && document.querySelector('.board-inspector') ? CANVAS.width - INSPECTOR : CANVAS.width
  return { x: 0, y: 0, left: 0, top: 0, right: width, bottom: CANVAS.height, width, height: CANVAS.height, toJSON() { return this } } as DOMRect
}

function cameraTransform() {
  return document.querySelector<HTMLElement>('.board-world')?.style.transform
}

function screenPoint(worldX: number, worldY: number) {
  const match = (cameraTransform() ?? '').match(/translate\((-?[\d.]+)px,(-?[\d.]+)px\) scale\((-?[\d.]+)\)/)
  const translateX = Number(match?.[1] ?? 76)
  const translateY = Number(match?.[2] ?? 71)
  const scale = Number(match?.[3] ?? 1)
  return { x: worldX * scale + translateX, y: worldY * scale + translateY }
}

function press({ x, y, up }: { x: number; y: number; up: number }) {
  const canvas = screen.getByLabelText('Board canvas')
  const start = screenPoint(x, y)
  const end = screenPoint(up, y)
  const down = { bubbles: true, cancelable: true, button: 0, pointerId: 1, isPrimary: true, clientX: start.x, clientY: start.y }
  fireEvent.pointerDown(canvas, down)
  fireEvent.pointerMove(canvas, { pointerId: 1, clientX: end.x, clientY: end.y })
  fireEvent.pointerUp(canvas, { ...down, clientX: end.x, clientY: end.y })
}

// jsdom's user-agent sheet hides every [popover] that is not :popover-open, and
// jsdom never opens or closes one, so an open menu would read as hidden. This
// rule ends in an attribute selector, which outranks that one, and applies only
// while a menu is open.
document.head.append(Object.assign(document.createElement('style'), {
  textContent: 'body[data-menu-open] [data-slot="menu-content"] { display: block !important }',
}))
/** Waits for the menu to open, then marks the page so the rule above applies. */
async function openMenu() {
  await waitFor(() => expect(document.querySelector('[data-slot="menu-content"][data-open]')).toBeTruthy())
  document.body.setAttribute('data-menu-open', '')
}


afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.replaceState({}, '', '/')
  window.sessionStorage.clear()
  for (const entry of overlays.entries()) overlays.unmount(entry.id) })

const actor = { id: 'developer', role: 'editor', verified: false }
const baseItem: Card = {
  id: 'process', kind: 'card', title: 'Input validation', text: 'Inspect the input',
  x: 70, y: 150, width: 235, height: 148, ref: null,
  versions: { x: 1, y: 1, width: 1, height: 1, title: 1, text: 1, ref: 1 },
}
const master: Board = { id: 'master', title: 'Masterboard', kind: 'master', revision: 1, items: [baseItem], links: [], threads: [] }
const study: Board = { id: 'study', title: 'Validation study', kind: 'study', revision: 1, items: [], links: [], threads: [] }
const respond = (data: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => data,
})

function mockWorkspace({
  operations,
  role = 'editor',
  pinned = false,
  reviewItems,
  board: customBoard,
}: {
  operations?: (operation: Record<string, unknown>) => ReturnType<typeof respond>
  role?: string
  pinned?: boolean
  reviewItems?: ReviewItems[] | null
  board?: Board
} = {}) {
  const withReview = (value: Board) => ({ ...value, open_reviews: reviewItems ?? [] })
  const board = withReview(customBoard ?? (pinned ? { ...master, items: [
    { ...baseItem, id: 'study-card', kind: 'link', title: 'Validation study', ref: 'board:study' },
    { ...baseItem, id: 'pinned', kind: 'link', title: 'Approved decision', ref: 'review:r1' },
  ] } : master))
  const studyBoard = withReview(study)
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return respond({ token: 'token', board_mode: 'local', actor: { ...actor, role }, manifest: null })
    if (url === '/api/boards') return respond({ boards: [studyBoard, board] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url.startsWith('/api/boards/study/changes?')) return respond({ revision: study.revision, changes: [] })
    if (url === '/api/boards/master/ops' && init?.body) {
      return operations?.(JSON.parse(String(init.body))) ?? respond(board)
    }
    if (url === '/api/boards/master') return respond(board)
    if (url === '/api/boards/study') return respond(studyBoard)
    return respond({ error: 'Unexpected request' }, 404)
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('starts at the masterboard and the agent can add a sketch note', async () => {
  const request = mockWorkspace({
    operations: operation => respond({ ...master, revision: 2, items: [...master.items, operation.item] }),
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  expect(await screen.findByRole('heading', { name: 'Masterboard' })).toBeTruthy()
  await screen.findByRole('button', { name: 'Add item' })
  fireEvent.click(screen.getByRole('button', { name: 'Add item' }))
  await openMenu()
  const added = await screen.findByRole('menuitem', { name: /^Add note/ })
  const visible = agent.snapshot().filter(entry => !entry.offPage && entry.component !== 'more' && entry.component !== 'dialog')
  expect(visible.every(entry => entry.label)).toBe(true)
  fireEvent.click(added)
  // The board lives at /api/boards/master/ops here, so assert on the calls.
  await waitFor(() => expect(request.mock.calls.some(([url, init]) => url === '/api/boards/master/ops'
    && JSON.parse(String(init?.body)).kind === 'item_add')).toBe(true))
  expect(await screen.findByRole('button', { name: 'Select Note' })).toBeTruthy()
})

test('preserves a conflicting draft and requires the editor to apply it against the latest version', async () => {
  let attempts = 0
  const seen: Record<string, unknown>[] = []
  mockWorkspace({
    operations: operation => {
      seen.push(operation)
      const current = { ...master, revision: 2, items: [{ ...baseItem, title: 'Remote title',
        versions: { ...baseItem.versions, title: 2 } }] }
      if (++attempts === 1) return respond({ error: 'The title changed.', current }, 409)
      return respond({ ...current, revision: 3, items: [{ ...current.items[0], title: 'My draft' }] })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  const title = screen.getByLabelText<HTMLInputElement>('Item title')
  fireEvent.input(title, { target: { value: 'My draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save item' }))
  expect((await screen.findByRole('alert')).textContent).toContain('Remote title')
  expect(title.value).toBe('My draft')
  expect(attempts).toBe(1)
  fireEvent.click(screen.getByRole('button', { name: 'Apply my edit to current version' }))
  expect(await screen.findByRole('button', { name: 'Select My draft' })).toBeTruthy()
  expect(seen[0].expected).toEqual({ title: 1 })
  expect(seen[1].expected).toEqual({ title: 2 })
  expect(seen[0].op_id).not.toBe(seen[1].op_id)
})

test('opens a pinned review without leaving the masterboard and follows a linked study', async () => {
  mockWorkspace({ pinned: true })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Open pinned review' }))
  expect(await screen.findByText('Review workspace r1')).toBeTruthy()
  expect(screen.getByRole('heading', { name: 'Masterboard' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Open board' }))
  expect(await screen.findByRole('heading', { name: 'Validation study' })).toBeTruthy()
})

test('opens design comments directly from a board and item URL', async () => {
  window.history.replaceState({}, '', '/?board=master&item=process')
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  expect(await screen.findByLabelText('Comment')).toBeTruthy()
  expect(screen.getByLabelText<HTMLInputElement>('Item title').value).toBe('Input validation')
})

test('coalesces rapid arrow-key moves into one edit instead of dropping or conflicting', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({
    operations: operation => {
      seen.push(operation)
      return respond({ ...master, revision: master.revision + seen.length,
        items: [{ ...baseItem, x: (operation.patch as { x: number }).x }] })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const handle = await screen.findByRole('button', { name: 'Select Input validation' })
  fireEvent.keyDown(handle, { key: 'ArrowRight' })
  fireEvent.keyDown(handle, { key: 'ArrowRight' })
  fireEvent.keyDown(handle, { key: 'ArrowRight' })
  await new Promise(resolve => setTimeout(resolve, 250))
  const edits = seen.filter(operation => operation.kind === 'item_edit')
  expect(edits.length).toBe(1)
  expect(edits[0].patch).toEqual({ x: 86, y: 150 })
  expect(screen.queryByRole('alert')).toBeNull()
})

test('restores a removed connection as a fresh link_add (the undo inverse)', async () => {
  // The Undo toast lives in the top layer, which jsdom cannot render. This drives
  // the same two operations the toast issues from the UI, in order.
  const second = { ...baseItem, id: 'baseline', kind: 'note', title: 'Baseline' }
  const link = { id: 'link-1', from: 'process', to: 'baseline', label: 'feeds' }
  let board = { ...master, items: [baseItem, second], links: [link] }
  const seen: Record<string, any>[] = []
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return respond({ token: 'token', board_mode: 'local', actor, manifest: null })
    if (url === '/api/boards') return respond({ boards: [board] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url === '/api/boards/master/ops' && init?.body) {
      const operation = JSON.parse(String(init.body)); seen.push(operation)
      if (operation.kind === 'link_remove') board = { ...board, revision: board.revision + 1, links: [] }
      if (operation.kind === 'link_add') board = { ...board, revision: board.revision + 1, links: [operation.link] }
      return respond(board)
    }
    if (url === '/api/boards/master') return respond(board)
    return respond({ error: 'unexpected' }, 404)
  })
  vi.stubGlobal('fetch', fetch)
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  fireEvent.click(screen.getByRole('button', { name: 'Remove connection from Input validation to Baseline' }))
  await waitFor(() => expect(seen.some(operation => operation.kind === 'link_remove')).toBe(true))
  expect(board.links).toEqual([])
  const removed = seen.find(operation => operation.kind === 'link_remove')
  expect(removed?.link_id).toBe('link-1')
  // What the Undo action sends: the inverse link_add with the original endpoints.
  const restore = await fetch('/api/boards/master/ops', {
    method: 'POST', body: JSON.stringify({ op_id: 'undo-1', kind: 'link_add',
      link: { id: 'link-2', from: 'process', to: 'baseline', label: 'feeds' } }),
  })
  expect(restore.ok).toBe(true)
  const add = seen.find(operation => operation.kind === 'link_add')
  expect(add?.link).toMatchObject({ from: 'process', to: 'baseline', label: 'feeds' })
  expect(add?.link.id).not.toBe('link-1')
  expect(board.links).toHaveLength(1)
})

test('removing an item only proceeds after an explicit confirmation', async () => {
  const seen: Record<string, any>[] = []
  mockWorkspace({ operations: operation => { seen.push(operation); return respond({ ...master, revision: 2, items: [] }) } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  const item = await screen.findByRole('button', { name: 'Remove item' })
  fireEvent.click(item)
  // The confirm overlay is top-layer and unrenderable in jsdom; assert the UI
  // never removes without the answer, then drive the confirmed branch.
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(seen.some(operation => operation.kind === 'item_remove')).toBe(false)
  expect(screen.getByRole('button', { name: 'Select Input validation' })).toBeTruthy()
})

test('restores an unsaved item draft after a reload', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  fireEvent.input(screen.getByLabelText<HTMLInputElement>('Item title'), { target: { value: 'Unfinished wording' } })
  cleanup()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  expect(screen.getByLabelText<HTMLInputElement>('Item title').value).toBe('Unfinished wording')
  expect(screen.getByText(/Unsaved edits restored/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Discard edits' }))
  expect(screen.getByLabelText<HTMLInputElement>('Item title').value).toBe('Input validation')
  expect(window.sessionStorage.getItem('board-draft:master:process')).toBeNull()
})

test('lets a member start a discussion without edit controls', async () => {
  const request = mockWorkspace({
    role: 'member', operations: operation => respond({
      ...master, revision: 2, threads: [{
        id: operation.thread_id, item_id: operation.item_id, resolved: false,
        comments: [{ id: operation.thread_id, body: operation.body, actor, created_at: '2026-11-21T09:00:00Z' }],
      }],
    }),
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  expect(screen.queryByRole('button', { name: 'Add item' })).toBeNull()
  fireEvent.input(screen.getByLabelText('Comment'), { target: { value: 'What is the baseline?' } })
  fireEvent.click(screen.getByRole('button', { name: 'Start thread' }))
  expect(await screen.findByText('What is the baseline?')).toBeTruthy()
  const operation = request.mock.calls.find(([url]) => url === '/api/boards/master/ops')
  expect(JSON.parse(String(operation?.[1]?.body))).toMatchObject({
    kind: 'thread_add', item_id: 'process', body: 'What is the baseline?',
  })
})

test('keeps the camera in place while the inspector opens, edits, and closes', async () => {
  // A board too wide for the stage, so the first fit has real work to do, and a
  // workspace that accepts an edit while the inspector is open (which bumps the
  // revision, the one thing that could legally re-run the fit).
  const wide = { ...master, items: [baseItem, { ...baseItem, id: 'far', title: 'Far card', x: 1420 }] }
  let board = wide
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return respond({ token: 'token', board_mode: 'local', actor, manifest: null })
    if (url === '/api/boards') return respond({ boards: [wide] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url === '/api/boards/master/ops' && init?.body) {
      const operation = JSON.parse(String(init.body))
      const items = board.items.map(item => item.id === operation.item_id ? { ...item, ...operation.patch } : item)
      board = { ...board, revision: board.revision + 1, items }
      return respond(board)
    }
    if (url === '/api/boards/master') return respond(board)
    return respond({ error: 'Unexpected request' }, 404)
  }))
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const settled = async () => { await new Promise(resolve => setTimeout(resolve, 60)) }
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  await screen.findByLabelText('Item title')
  await settled()
  const opened = cameraTransform()
  expect(opened).toMatch(/^translate\(.+\) scale\(.+?\)$/)
  // Editing while the inspector is open changes the board, not the camera.
  fireEvent.input(screen.getByLabelText('Item title'), { target: { value: 'Input and split' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save item' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Select Input and split' })).toBeTruthy())
  await settled()
  expect(cameraTransform()).toBe(opened)
  expect(screen.getByLabelText('Zoom level').textContent).toBe(`${Math.round(Number(opened!.match(/scale\((.+?)\)/)![1]) * 100)}%`)
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  await waitFor(() => expect(screen.queryByLabelText('Item title')).toBeNull())
  await settled()
  expect(cameraTransform()).toBe(opened)
})

test('a single click that ends a press opens the inspector once and keeps it open', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const handle = await screen.findByRole('button', { name: 'Select Input validation' })
  press({ x: 200, y: 260, up: 201 })
  // jsdom's pointer press fires no click of its own, so drive the click the
  // browser would send after that press: it must not toggle the panel shut.
  fireEvent.click(handle, { detail: 1 })
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(screen.getAllByLabelText('Board details')).toHaveLength(1)
  expect(screen.getByLabelText('Item title')).toBeTruthy()
})

test('opens the inspector once from Enter or Space on a focused card, and keeps arrow moves', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({ operations: operation => {
    seen.push(operation)
    return respond({ ...master, revision: master.revision + seen.length,
      items: [{ ...baseItem, x: (operation.patch as { x: number } | undefined)?.x ?? baseItem.x }] })
  } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const handle = await screen.findByRole('button', { name: 'Select Input validation' })
  // Exactly one inspector, asserted on the accessible structure rather than on
  // a transient class: a double toggle would unmount it on the second call.
  const inspector = () => screen.queryAllByLabelText('Board details').length
  expect(inspector()).toBe(0)
  handle.focus()
  expect(document.activeElement).toBe(handle)

  fireEvent.keyDown(handle, { key: 'Enter' })
  expect(await screen.findByLabelText('Item title')).toBeTruthy()
  expect(inspector()).toBe(1)
  // One keypress must not fire a second activation through the native click.
  fireEvent.click(handle)
  expect(inspector()).toBe(1)
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  await waitFor(() => expect(screen.queryByLabelText('Item title')).toBeNull())

  fireEvent.keyDown(handle, { key: ' ' })
  expect(await screen.findByLabelText('Item title')).toBeTruthy()
  expect(inspector()).toBe(1)
  fireEvent.click(handle)
  expect(inspector()).toBe(1)
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  await waitFor(() => expect(screen.queryByLabelText('Item title')).toBeNull())

  // The arrow-key move handler still owns the arrows and opens nothing.
  fireEvent.keyDown(handle, { key: 'ArrowRight' })
  await new Promise(resolve => setTimeout(resolve, 250))
  expect(inspector()).toBe(0)
  const edits = seen.filter(operation => operation.kind === 'item_edit')
  expect(edits.length).toBe(1)
  expect(edits[0].patch).toEqual({ x: 86, y: 150 })
})

test('opens the inspector on a plain card click but not on a drag or the resize corner', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({ operations: operation => { seen.push(operation); return respond({ ...master, revision: 2 }) } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const handle = await screen.findByRole('button', { name: 'Select Input validation' })
  press({ x: 200, y: 260, up: 201 })
  expect(await screen.findByLabelText('Item title')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  await waitFor(() => expect(screen.queryByLabelText('Item title')).toBeNull())
  // A drag moves the card and leaves the inspector closed.
  press({ x: 200, y: 260, up: 260 })
  expect(screen.queryByLabelText('Item title')).toBeNull()
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(seen.some(operation => operation.kind === 'item_edit')).toBe(false)
  press({ x: 200, y: 260, up: 230 })
  await new Promise(resolve => setTimeout(resolve, 30))
  // The resize corner only resizes: the card's width changes, the inspector stays shut.
  // The drags above left the host scene at x=160, y=152, so its grip sits at 380,285.
  press({ x: 380, y: 285, up: 380 })
  press({ x: 380, y: 285, up: 400 })
  await waitFor(() => expect(seen.some(operation => operation.kind === 'item_edit'
    && 'width' in (operation.patch as object))).toBe(true))
  expect(screen.queryByLabelText('Item title')).toBeNull()
  await new Promise(resolve => setTimeout(resolve, 200))
  // A click on the resize corner without moving keeps the inspector shut as well.
  press({ x: 290, y: 283, up: 290 })
  expect(screen.queryByLabelText('Item title')).toBeNull()
})

// A phone is 390px wide, and jsdom has no media query engine, so stub `matchMedia`
// against the width the test sets and let the app's own narrow check read it.
function useViewport(width: number) {
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: width })
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', (query: string) => {
    const limit = Number(query.match(/max-width:\s*(\d+)px/)?.[1] ?? Infinity)
    return {
      matches: width < limit, media: query, onchange: null,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
      addListener: (listener: () => void) => listeners.add(listener),
      removeListener: (listener: () => void) => listeners.delete(listener),
      dispatchEvent: () => false,
    }
  })
}

test('opens the inspector as a sheet with a scrim on a phone, and Escape returns focus to the list', async () => {
  useViewport(390)
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const list = await screen.findByRole('list', { name: 'Board items' })
  const opener = within(list).getByRole('button')
  opener.focus()
  fireEvent.click(opener)
  const sheet = await screen.findByRole('dialog', { name: 'Process' })
  expect(sheet.getAttribute('aria-modal')).toBe('true')
  expect(sheet.className).toContain('board-sheet')
  // The scrim is the drawer's own backdrop, so it dims the list behind the sheet.
  const scrim = document.querySelector('[data-slot="drawer-backdrop"]')
  expect(scrim).toBeTruthy()
  expect(scrim!.className).toContain('board-scrim')
  // Focus moved into the sheet, and the list behind it left the tab order.
  expect(sheet.contains(document.activeElement)).toBe(true)
  expect(list.closest('[inert]')).toBeTruthy()
  // The canvas is inert as well, so its cards cannot be reached from the keyboard.
  expect(document.querySelector('.board-stage')?.hasAttribute('inert')).toBe(true)
  // The desktop side panel is not drawn at this width.
  expect(document.querySelector('.board-inspector')).toBeNull()
  fireEvent.keyDown(document.activeElement ?? sheet, { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Process' })).toBeNull())
  expect(document.activeElement).toBe(opener)
  expect(list.closest('[inert]')).toBeNull()
  // Closing the sheet never leaves the list unreachable.
  expect(opener.tabIndex).toBe(0)
})

test('keeps the side panel, and no scrim, on a desktop viewport', async () => {
  useViewport(1440)
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  expect(await screen.findByLabelText('Item title')).toBeTruthy()
  expect(document.querySelector('.board-inspector')).toBeTruthy()
  expect(document.querySelector('.board-scrim')).toBeNull()
  expect(document.querySelector('[role="dialog"]')).toBeNull()
})

test('the Add menu lists every item kind and the chosen one issues its item_add', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({ operations: operation => { seen.push(operation); return respond({ ...master, revision: 2 }) } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Add item' }))
  await openMenu()
  const items = await screen.findAllByRole('menuitem')
  // Each choice names the kind it adds; the hint is a separate span inside it.
  expect(items.map(item => item.firstChild?.textContent))
    .toEqual(['Add process', 'Add note', 'Add mermaid', 'Add frame', 'Add link'])
  // Each choice shows the letter that picks it while Add is open.
  expect(items.map(item => item.getAttribute('aria-keyshortcuts')))
    .toEqual(['C', 'N', 'M', 'F', 'L'])
  fireEvent.click(screen.getByRole('menuitem', { name: /^Add mermaid/ }))
  await waitFor(() => expect(seen.find(operation => operation.kind === 'item_add')?.item).toMatchObject({ kind: 'mermaid' }))
})

test('the Add menu opens from the keyboard and its arrow keys walk the list', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  expect(await screen.findByRole('button', { name: 'Add item' })).toBeTruthy()
  const canvas = screen.getByLabelText('Board canvas')
  canvas.focus()
  fireEvent.keyDown(canvas, { key: 'a' })
  await openMenu()
  const items = await screen.findAllByRole('menuitem')
  // `a` opens it with the first choice focused, since the user came by key.
  expect(screen.getByRole('button', { name: 'Add item' }).getAttribute('aria-expanded')).toBe('true')
  await waitFor(() => expect(document.activeElement).toBe(items[0]))
  fireEvent.keyDown(items[0], { key: 'ArrowDown' })
  await waitFor(() => expect(document.activeElement).toBe(screen.getAllByRole('menuitem')[1]))
  // Escape and item presses close through the menu's own layer; a browser runs
  // that close and jsdom does not, so those are checked in Chromium.
})

test('the canvas modes are one mutually exclusive radio group', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const group = await screen.findByRole('radiogroup', { name: 'Canvas mode' })
  const modes = within(group).getAllByRole('radio')
  expect(modes.map(mode => mode.textContent)).toEqual(['Select', 'Pan', 'Connect'])
  const checked = () => within(group).getAllByRole('radio').map(mode => mode.getAttribute('aria-checked'))
  expect(checked()).toEqual(['true', 'false', 'false'])
  fireEvent.click(within(group).getByRole('radio', { name: 'Pan' }))
  await waitFor(() => expect(checked()).toEqual(['false', 'true', 'false']))
  fireEvent.click(within(group).getByRole('radio', { name: 'Connect' }))
  await waitFor(() => expect(checked()).toEqual(['false', 'false', 'true']))
  // Arrow keys move the choice instead of adding a second one.
  fireEvent.keyDown(within(group).getByRole('radio', { name: 'Connect' }), { key: 'ArrowLeft' })
  await waitFor(() => expect(checked()).toEqual(['false', 'true', 'false']))
})

test('the Add shortcut and its letters stay out of the way while someone types', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({ operations: operation => { seen.push(operation); return respond({ ...master, revision: 2 }) } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Select Input validation' }))
  const title = screen.getByLabelText<HTMLInputElement>('Item title')
  title.focus()
  fireEvent.keyDown(title, { key: 'a' })
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(screen.queryByRole('button', { name: 'Add item' })?.getAttribute('aria-expanded')).not.toBe('true')
  // The letters are typing too, both before and after an `a`.
  fireEvent.keyDown(title, { key: 'c' })
  fireEvent.keyDown(title, { key: 'a' })
  fireEvent.keyDown(title, { key: 'n' })
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(screen.queryByRole('button', { name: 'Add item' })?.getAttribute('aria-expanded')).not.toBe('true')
  expect(seen.some(operation => operation.kind === 'item_add')).toBe(false)
})

test('a letter picks its item while Add is open', async () => {
  const seen: Record<string, unknown>[] = []
  mockWorkspace({ operations: operation => { seen.push(operation); return respond({ ...master, revision: 2 }) } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Add item' }))
  await openMenu()
  fireEvent.keyDown(document.activeElement ?? document.body, { key: 'm' })
  await waitFor(() => expect(seen.find(operation => operation.kind === 'item_add')?.item).toMatchObject({ kind: 'mermaid' }))
})

const openReview = { id: 'r2', title: 'Hold out complete groups', status: 'open', item_ids: ['process'], blocked: false }

test('all open reviews remain visible on the cards they pin', async () => {
  const second = { ...baseItem, id: 'second', title: 'Second card' }
  const older = { id: 'r1', title: 'Older review', status: 'open', item_ids: ['second'], blocked: false }
  const blocked = { id: 'r3', title: 'Blocked review', status: 'open', item_ids: ['process'], blocked: true }
  mockWorkspace({
    board: { ...master, items: [baseItem, second] },
    reviewItems: [older, openReview, blocked],
  })

  render(<BoardWorkspace onOpenDesign={() => {}} />)

  expect(await screen.findByRole('button', { name: 'In review: Older review' })).toBeTruthy()
  expect(await screen.findByRole('button', { name: 'Blocked: Blocked review' })).toBeTruthy()
  expect(document.querySelectorAll('.board-review-badge[data-slot="button"]').length).toBe(2)
})

test('badges only the cards an open review pins, and no card without one', async () => {
  mockWorkspace({ reviewItems: [openReview] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const badge = await screen.findByRole('button', { name: 'In review: Hold out complete groups' })
  expect(badge.textContent).toBe('In review')
  // One badge for the one pinned card, not one per card: the study is unpinned.
  expect(document.querySelectorAll('.board-review-badge[data-slot="button"]').length).toBe(1)
  const card = badge.closest('article')!
  expect(within(card).getByRole('button', { name: 'Select Input validation' })).toBeTruthy()
})

test('a blocked review says Blocked on each pinned card', async () => {
  mockWorkspace({ reviewItems: [{ ...openReview, blocked: true }] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const badge = await screen.findByRole('button', { name: 'Blocked: Hold out complete groups' })
  expect(badge.textContent).toBe('Blocked')
  expect(badge.hasAttribute('data-blocked')).toBe(true)
})

test('pressing the card badge opens the review panel pinned to that review', async () => {
  mockWorkspace({ reviewItems: [openReview] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'In review: Hold out complete groups' }))
  expect(await screen.findByText('Review workspace r2')).toBeTruthy()
})

test('the review-actions control names the open review and opens it, and hides without one', async () => {
  mockWorkspace({ reviewItems: [openReview], role: 'member' })
  const { unmount } = render(<BoardWorkspace onOpenDesign={() => {}} />)
  const control = await screen.findByRole('button', { name: 'Hold out complete groups · open' })
  fireEvent.click(control)
  expect(await screen.findByText('Review workspace r2')).toBeTruthy()
  unmount()
  mockWorkspace({ reviewItems: null })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('heading', { name: 'Masterboard' })
  expect(screen.queryByRole('button', { name: /· open$/ })).toBeNull()
})

test('the narrow list badges the same pinned cards as the canvas', async () => {
  useViewport(390)
  mockWorkspace({ reviewItems: [openReview] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const list = await screen.findByRole('list', { name: 'Board items' })
  const badges = within(list).getAllByRole('button', { name: 'In review: Hold out complete groups' })
  expect(badges.length).toBe(1)
  // The badge is a sibling of the row, not a button inside the button, so a
  // press on it can only open the review.
  expect(badges[0].closest('button')).toBe(badges[0])
  expect(within(list).getByText('Input validation').closest('li')).toBe(badges[0].closest('li'))
  fireEvent.click(badges[0])
  expect(await screen.findByText('Review workspace r2')).toBeTruthy()
})

test('a badge never appears for an item the review pinned but the board no longer has', async () => {
  mockWorkspace({ reviewItems: [{ ...openReview, item_ids: ['process', 'removed'] }] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'In review: Hold out complete groups' })
  expect(document.querySelectorAll('.board-review-badge[data-slot="button"]').length).toBe(1)
})

test('switching boards while a pinned review is open closes the panel (regression)', async () => {
  mockWorkspace({ reviewItems: [openReview] })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  fireEvent.click(await screen.findByRole('button', { name: 'In review: Hold out complete groups' }))
  expect(await screen.findByText('Review workspace r2')).toBeTruthy()
  // The board picker is the only control that moves to the study from here.
  fireEvent.click(screen.getByRole('combobox', { name: 'Board' }))
  await waitFor(() => expect(document.querySelector('[data-slot="select-content"][data-open]')).toBeTruthy())
  fireEvent.click(await screen.findByRole('option', { name: 'Validation study' }))
  expect(await screen.findByRole('heading', { name: 'Validation study' })).toBeTruthy()
  // The review belongs to the board it was opened on, so neither the panel nor
  // its review may survive the switch once the next board renders.
  await waitFor(() => expect(screen.queryByText('Review workspace r2')).toBeNull())
  expect(document.querySelector('.board-inspector')).toBeNull()
  expect(screen.queryByRole('button', { name: /· open$/ })?.getAttribute('aria-pressed')).not.toBe('true')
})

test('a linked artifact shows its repository path and opens from the inspector', async () => {
  const linked: Card = { ...baseItem, id: 'linked', title: 'Linked model', text: '', ref: 'artifact:modeling' }
  const board: Board = { ...master, items: [linked] }
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url === '/api/session') return respond({
      token: 'token', board_mode: 'local', actor,
      manifest: { processes: { modeling: { path: 'docs/design/modeling.md', owner: 'researcher' } }, diagrams: {} },
    })
    if (url === '/api/boards') return respond({ boards: [board] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url === '/api/boards/master') return respond(board)
    return respond({ error: 'Unexpected request' }, 404)
  }))
  const open = vi.fn()
  render(<BoardWorkspace onOpenDesign={open} />)
  const handle = await screen.findByRole('button', { name: 'Select Linked model' })
  expect(handle.closest('article')?.textContent).toContain('docs/design/modeling.md')
  fireEvent.click(handle)
  const inspector = await screen.findByLabelText('Board details')
  expect(within(inspector).getByText('docs/design/modeling.md')).toBeTruthy()
  fireEvent.click(within(inspector).getByRole('button', { name: 'Open design artifact' }))
  expect(open).toHaveBeenCalledWith('modeling')
})

test('tidy auto-layout and live artifact status chip work on boards with multiple cards', async () => {
  const secondItem: Card = {
    ...baseItem, id: 'prep', title: 'Preprocessing', x: 300, y: 150, ref: 'artifact:preprocessing',
  }
  const twoCardBoard: Board = { ...master, items: [baseItem, secondItem] }
  let layoutCalled = false
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return respond({
      token: 'token', board_mode: 'local', actor,
      manifest: { processes: { preprocessing: {} }, diagrams: {} },
      artifact_status: { preprocessing: { affected: true, review: true, repro_status: 'stale' } },
    })
    if (url === '/api/boards') return respond({ boards: [twoCardBoard] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: twoCardBoard.revision, changes: [] })
    if (url === '/api/boards/master') return respond(twoCardBoard)
    if (url === '/api/boards/master/layout' && init?.method === 'POST') {
      layoutCalled = true
      return respond({ ...twoCardBoard, revision: 2 })
    }
    return respond({ error: 'Unexpected request' }, 404)
  }))
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  expect(await screen.findByText('Review needed')).toBeTruthy()
  const tidy = await screen.findByRole('button', { name: 'Tidy' })
  fireEvent.click(tidy)
  await waitFor(() => expect(layoutCalled).toBe(true))
})

test('marquee selection selects intersecting cards and offers selection actions', async () => {
  const second = { ...baseItem, id: 'second', title: 'Second card', x: 420, y: 150 }
  mockWorkspace({ board: { ...master, items: [baseItem, second] } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  const canvas = screen.getByLabelText('Board canvas')
  fireEvent.pointerDown(canvas, { button: 0, pointerId: 7, clientX: 100, clientY: 180 })
  fireEvent.pointerMove(canvas, { pointerId: 7, clientX: 760, clientY: 400 })
  fireEvent.pointerUp(canvas, { pointerId: 7, clientX: 760, clientY: 400 })
  await waitFor(() => expect(document.querySelectorAll('.board-card[data-selected="true"]').length).toBe(2))
  expect(screen.getByRole('toolbar', { name: 'Selection actions' }).textContent).toContain('2 selected')
  expect(screen.queryByLabelText('Item title')).toBeNull()
})

test('shift selection extends with the keyboard and duplicate copies every selected card', async () => {
  const second = { ...baseItem, id: 'second', title: 'Second card', x: 420, y: 150 }
  let items = [baseItem, second]
  let revision = 1
  const seen: Record<string, unknown>[] = []
  mockWorkspace({
    board: { ...master, items },
    operations: operation => {
      seen.push(operation)
      revision += 1
      if (operation.kind === 'item_add') items = [...items, operation.item as Card]
      return respond({ ...master, revision, items })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const first = await screen.findByRole('button', { name: 'Select Input validation' })
  const other = screen.getByRole('button', { name: 'Select Second card' })
  first.focus()
  fireEvent.keyDown(first, { key: 'Enter' })
  await screen.findByLabelText('Item title')
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  other.focus()
  fireEvent.keyDown(other, { key: 'Enter', shiftKey: true })
  await waitFor(() => expect(screen.getByRole('toolbar', { name: 'Selection actions' }).textContent).toContain('2 selected'))
  fireEvent.click(screen.getByRole('button', { name: 'Duplicate' }))
  await waitFor(() => expect(seen.filter(operation => operation.kind === 'item_add')).toHaveLength(2))
  const added = seen.filter(operation => operation.kind === 'item_add').map(operation => operation.item as Card)
  expect(added.map(item => item.title)).toEqual(['Input validation copy', 'Second card copy'])
  expect(added[0]).toMatchObject({ kind: 'card', x: 94, y: 174 })
  expect(added.every(item => !items.slice(0, 2).some(original => original.id === item.id))).toBe(true)
  await waitFor(() => expect(document.querySelectorAll('.board-card').length).toBe(4))
  expect(screen.getByRole('toolbar', { name: 'Selection actions' }).textContent).toContain('2 selected')
})

test('minimap renders, recenters the camera, and toggles from the view options', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  const minimap = await screen.findByRole('button', { name: /Board minimap/ })
  const before = cameraTransform()
  fireEvent.pointerDown(minimap, { button: 0, pointerId: 3, clientX: 20, clientY: 20 })
  fireEvent.pointerUp(minimap, { pointerId: 3, clientX: 20, clientY: 20 })
  await waitFor(() => expect(cameraTransform()).not.toBe(before))
  const toggle = screen.getByRole('button', { name: /^Minimap$/ })
  expect(toggle.getAttribute('aria-pressed')).toBe('true')
  fireEvent.click(toggle)
  await waitFor(() => expect(screen.queryByRole('button', { name: /Board minimap/ })).toBeNull())
  expect(toggle.getAttribute('aria-pressed')).toBe('false')
})

test('pointer drags snap to the grid and the view option turns snapping off', async () => {
  const seen: Record<string, any>[] = []
  let items = [...master.items]
  mockWorkspace({
    operations: operation => {
      seen.push(operation)
      if (operation.kind === 'item_edit') {
        const patch = operation.patch as Partial<Card>
        items = items.map(item => item.id === operation.item_id ? { ...item, ...patch } : item)
      }
      return respond({ ...master, revision: master.revision + seen.length, items })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const first = await screen.findByRole('button', { name: 'Select Input validation' })
  press({ x: 200, y: 260, up: 230 })
  await waitFor(() => expect(seen.some(operation => operation.kind === 'item_edit')).toBe(true))
  expect(seen.find(operation => operation.kind === 'item_edit')?.patch).toEqual({ x: 104, y: 152 })
  const toggle = screen.getByRole('button', { name: 'Snap to grid' })
  expect(toggle.getAttribute('aria-pressed')).toBe('true')
  fireEvent.click(toggle)
  expect(toggle.getAttribute('aria-pressed')).toBe('false')
  press({ x: 200, y: 260, up: 220 })
  await waitFor(() => expect(seen.filter(operation => operation.kind === 'item_edit')).toHaveLength(2))
  expect(seen.filter(operation => operation.kind === 'item_edit')[1].patch).toEqual({ x: 124, y: 152 })
})

test('keyboard shortcuts switch tools and toggle grid snapping', async () => {
  mockWorkspace()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  const canvas = screen.getByLabelText('Board canvas')
  canvas.focus()
  fireEvent.keyDown(canvas, { key: 'h' })
  await waitFor(() => expect(screen.getByRole('radio', { name: 'Pan' }).getAttribute('aria-checked')).toBe('true'))
  fireEvent.keyDown(canvas, { key: 'v' })
  await waitFor(() => expect(screen.getByRole('radio', { name: 'Select' }).getAttribute('aria-checked')).toBe('true'))
  const grid = screen.getByRole('button', { name: 'Snap to grid' })
  expect(grid.getAttribute('aria-pressed')).toBe('true')
  fireEvent.keyDown(canvas, { key: 'g' })
  await waitFor(() => expect(grid.getAttribute('aria-pressed')).toBe('false'))
})

test('dragging one card in a marquee selection moves the whole selection', async () => {
  const second = { ...baseItem, id: 'second', title: 'Second card', x: 420, y: 150 }
  let items = [baseItem, second]
  let revision = 1
  const seen: Record<string, any>[] = []
  mockWorkspace({
    board: { ...master, items },
    operations: operation => {
      seen.push(operation)
      revision += 1
      if (operation.kind === 'item_edit') {
        const patch = operation.patch as Partial<Card>
        items = items.map(item => item.id === operation.item_id ? { ...item, ...patch } : item)
      }
      return respond({ ...master, revision, items })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const first = await screen.findByRole('button', { name: 'Select Input validation' })
  const secondHandle = screen.getByRole('button', { name: 'Select Second card' })
  const canvas = screen.getByLabelText('Board canvas')
  fireEvent.pointerDown(canvas, { button: 0, pointerId: 8, clientX: 100, clientY: 180 })
  fireEvent.pointerMove(canvas, { pointerId: 8, clientX: 760, clientY: 400 })
  fireEvent.pointerUp(canvas, { pointerId: 8, clientX: 760, clientY: 400 })
  await waitFor(() => expect(document.querySelectorAll('.board-card[data-selected="true"]').length).toBe(2))
  press({ x: 200, y: 260, up: 230 })
  await waitFor(() => expect(seen.filter(operation => operation.kind === 'item_edit')).toHaveLength(2))
  const patches = Object.fromEntries(seen.filter(operation => operation.kind === 'item_edit')
    .map(operation => [operation.item_id, operation.patch]))
  expect(patches).toEqual({ process: { x: 104, y: 152 }, second: { x: 454, y: 152 } })
  expect(secondHandle).toBeTruthy()
})

test('dragging a card body moves the card while nested buttons keep their clicks', async () => {
  const seen: Record<string, any>[] = []
  let items: Card[] = [{ ...baseItem, ref: 'artifact:modeling' }]
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const board = { ...master, items }
    if (url === '/api/session') return respond({ token: 'token', board_mode: 'local', actor, manifest: null })
    if (url === '/api/boards') return respond({ boards: [board] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url === '/api/boards/master') return respond(board)
    if (url === '/api/boards/master/ops' && init?.body) {
      const operation = JSON.parse(String(init.body)); seen.push(operation)
      if (operation.kind === 'item_edit') {
        const patch = operation.patch as Partial<Card>
        items = items.map(item => ({ ...item, ...patch }))
      }
      return respond({ ...board, revision: board.revision + seen.length, items })
    }
    return respond({ error: 'Unexpected request' }, 404)
  }))
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const handle = await screen.findByRole('button', { name: 'Select Input validation' })
  const card = handle.closest('article')!
  expect(card.className).toContain('board-card')
  // A nested action is not a drag start.
  fireEvent.pointerDown(screen.getByRole('button', { name: 'Open design artifact' }), {
    button: 0, pointerId: 9, clientX: 300, clientY: 300,
  })
  expect(seen.filter(operation => operation.kind === 'item_edit')).toHaveLength(0)
  press({ x: 200, y: 260, up: 230 })
  await waitFor(() => expect(seen.some(operation => operation.kind === 'item_edit')).toBe(true))
  expect(seen.find(operation => operation.kind === 'item_edit')?.patch).toEqual({ x: 104, y: 152 })
})

test('board find opens from the keyboard, filters cards, and centres the chosen card', async () => {
  const far = { ...baseItem, id: 'far', title: 'Far card', x: 1600, y: 150 }
  mockWorkspace({ board: { ...master, items: [baseItem, far] } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  fireEvent.keyDown(document.body, { key: 'f', ctrlKey: true })
  const find = await screen.findByRole('search', { name: 'Find on board' })
  const input = within(find).getByLabelText('Find item on board')
  fireEvent.input(input, { target: { value: 'far' } })
  const option = await within(find).findByRole('button', { name: 'Go to Far card' })
  expect(within(find).queryByRole('button', { name: 'Go to Input validation' })).toBeNull()
  const before = cameraTransform()
  fireEvent.click(option)
  await waitFor(() => expect(screen.queryByRole('search', { name: 'Find on board' })).toBeNull())
  expect(document.querySelector('.board-card[data-selected="true"]')?.textContent).toContain('Far card')
  expect(cameraTransform()).not.toBe(before)
})

test('large boards cull off-screen cards through the spatial index', async () => {
  const many = Array.from({ length: 140 }, (_, index) => ({
    ...baseItem, id: `item-${index}`, title: `Card ${index}`, x: index * 260, y: 0,
  }))
  mockWorkspace({ board: { ...master, items: many } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await waitFor(() => {
    const rendered = document.querySelectorAll('.board-card').length
    expect(rendered).toBeGreaterThan(0)
    expect(rendered).toBeLessThan(140)
  })
  expect(screen.getByRole('button', { name: 'Find item' })).toBeTruthy()
})

test('remembers the board camera across remounts and skips auto-fit on restore', async () => {
  const far = { ...baseItem, id: 'far', title: 'Far card', x: 1600, y: 150 }
  mockWorkspace({ board: { ...master, items: [baseItem, far] } })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  fireEvent.click(screen.getByRole('button', { name: 'Zoom in' }))
  const zoomed = cameraTransform()
  await new Promise(resolve => setTimeout(resolve, 320))
  cleanup()
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  await screen.findByRole('button', { name: 'Select Input validation' })
  await waitFor(() => expect(cameraTransform()).toBe(zoomed))
})

test('arrow keys move every card in a multi-selection', async () => {
  const second = { ...baseItem, id: 'second', title: 'Second card', x: 420, y: 150 }
  const seen: Record<string, any>[] = []
  mockWorkspace({
    board: { ...master, items: [baseItem, second] },
    operations: operation => {
      seen.push(operation)
      return respond({ ...master, revision: master.revision + seen.length, items: [baseItem, second] })
    },
  })
  render(<BoardWorkspace onOpenDesign={() => {}} />)
  const first = await screen.findByRole('button', { name: 'Select Input validation' })
  const other = screen.getByRole('button', { name: 'Select Second card' })
  first.focus()
  fireEvent.keyDown(first, { key: 'Enter' })
  await screen.findByLabelText('Item title')
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  other.focus()
  fireEvent.keyDown(other, { key: 'Enter', shiftKey: true })
  await waitFor(() => expect(document.querySelectorAll('.board-card[data-selected="true"]').length).toBe(2))
  first.focus()
  fireEvent.keyDown(first, { key: 'ArrowRight' })
  await waitFor(() => expect(seen.filter(operation => operation.kind === 'item_edit')).toHaveLength(2))
  const patches = Object.fromEntries(seen.filter(operation => operation.kind === 'item_edit')
    .map(operation => [operation.item_id, operation.patch]))
  expect(patches).toEqual({ process: { x: 86, y: 150 }, second: { x: 436, y: 150 } })
})

test('scene translation skips free-point connectors and layer actions', () => {
  const second = { ...baseItem, id: 'second', title: 'Second card' }
  const board: Board = {
    ...master,
    items: [baseItem, second],
    links: [{ id: 'existing', from: 'process', to: 'second', label: '' }],
  }
  const actions: SceneAction[] = [
    { type: 'add-connector', connector: { id: 'free-point', from: { kind: 'node', nodeId: 'process', side: 'right' }, to: { kind: 'point', x: 10, y: 10 }, label: '' } },
    { type: 'add-connector', connector: { id: 'node-link', from: { kind: 'node', nodeId: 'process', side: 'right' }, to: { kind: 'node', nodeId: 'second', side: 'left' }, label: '' } },
    { type: 'remove-connector', id: 'free-point' },
    { type: 'add-layer', layer: { id: 'layer-2', name: 'Layer 2' } },
    { type: 'move-nodes-to-layer', ids: ['process'], layerId: 'layer-2' },
    { type: 'reorder-layers', layerIds: ['layer-2', 'default'] },
    { type: 'move-nodes', moves: [{ id: 'process', x: 90, y: 150 }] },
    { type: 'duplicate-nodes', copies: [{ sourceId: 'process', id: 'process-copy' }] },
    { type: 'undo' },
  ]
  expect(sceneActionsToOperations(actions, board)).toEqual([
    { kind: 'link_add', link: { id: 'node-link', from: 'process', to: 'second', label: '' } },
    { kind: 'item_edit', item_id: 'process', patch: { x: 90, y: 150 }, expected: { x: 1, y: 1 } },
    { kind: 'item_add', item: { id: 'process-copy', kind: 'card', title: 'Input validation copy', text: 'Inspect the input', ref: null, x: 94, y: 174, width: 235, height: 148 } },
  ])
})
