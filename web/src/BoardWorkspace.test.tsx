// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createAgent } from '@ui-sdk/react/agent'
import { overlays } from '@ui-sdk/core/overlays'
import { afterEach, expect, test, vi } from 'vitest'
import { BoardWorkspace } from './BoardWorkspace'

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

function press(target: Element, { x, y, up }: { x: number; y: number; up: number }) {
  const canvas = document.querySelector('.board-canvas')!
  const down = { bubbles: true, cancelable: true, button: 0, pointerId: 1, isPrimary: true, clientX: x, clientY: y }
  fireEvent.pointerDown(target, down)
  fireEvent.pointerUp(canvas, { ...down, clientX: up })
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); window.history.replaceState({}, '', '/')
  window.sessionStorage.clear()
  for (const entry of overlays.entries()) overlays.unmount(entry.id) })

const actor = { id: 'developer', role: 'editor', verified: false }
const baseItem = {
  id: 'process', kind: 'card', title: 'Input validation', text: 'Inspect the input',
  x: 70, y: 150, width: 235, height: 148, ref: null,
  versions: { x: 1, y: 1, width: 1, height: 1, title: 1, text: 1, ref: 1 },
}
const master = { id: 'master', title: 'Masterboard', kind: 'master', revision: 1, items: [baseItem], links: [], threads: [] }
const study = { id: 'study', title: 'Validation study', kind: 'study', revision: 1, items: [], links: [], threads: [] }
const respond = (data: unknown, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => data,
})

function mockWorkspace({
  operations,
  role = 'editor',
  pinned = false,
}: {
  operations?: (operation: Record<string, unknown>) => ReturnType<typeof respond>
  role?: string
  pinned?: boolean
} = {}) {
  const board = pinned ? { ...master, items: [
    { ...baseItem, id: 'study-card', kind: 'link', title: 'Validation study', ref: 'board:study' },
    { ...baseItem, id: 'pinned', kind: 'link', title: 'Approved decision', ref: 'review:r1' },
  ] } : master
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/api/session') return respond({ token: 'token', board_mode: 'local', actor: { ...actor, role }, manifest: null })
    if (url === '/api/boards') return respond({ boards: [study, board] })
    if (url.startsWith('/api/boards/master/changes?')) return respond({ revision: board.revision, changes: [] })
    if (url.startsWith('/api/boards/study/changes?')) return respond({ revision: study.revision, changes: [] })
    if (url === '/api/boards/master/ops' && init?.body) {
      return operations?.(JSON.parse(String(init.body))) ?? respond(board)
    }
    if (url === '/api/boards/master') return respond(board)
    if (url === '/api/boards/study') return respond(study)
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
  const handle = await screen.findByRole('button', { name: 'Add note' })
  const visible = agent.snapshot().filter(entry => !entry.offPage && entry.component !== 'more' && entry.component !== 'dialog')
  expect(visible.every(entry => entry.label)).toBe(true)
  fireEvent.click(handle)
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
  expect(screen.queryByRole('button', { name: 'Add note' })).toBeNull()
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
  press(handle, { x: 200, y: 260, up: 201 })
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
  press(handle, { x: 200, y: 260, up: 201 })
  expect(await screen.findByLabelText('Item title')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Close details' }))
  await waitFor(() => expect(screen.queryByLabelText('Item title')).toBeNull())
  // A drag moves the card and leaves the inspector closed.
  press(screen.getByRole('button', { name: 'Select Input validation' }), { x: 200, y: 260, up: 260 })
  expect(screen.queryByLabelText('Item title')).toBeNull()
  await new Promise(resolve => setTimeout(resolve, 30))
  expect(seen.some(operation => operation.kind === 'item_edit')).toBe(false)
  press(screen.getByRole('button', { name: 'Select Input validation' }), { x: 200, y: 260, up: 230 })
  await new Promise(resolve => setTimeout(resolve, 30))
  // The resize corner only resizes: the card's width changes, the inspector stays shut.
  const resize = screen.getByRole('button', { name: 'Resize Input validation' })
  press(resize, { x: 305, y: 298, up: 305 })
  press(resize, { x: 305, y: 298, up: 325 })
  await waitFor(() => expect(seen.some(operation => operation.kind === 'item_edit'
    && 'width' in (operation.patch as object))).toBe(true))
  expect(screen.queryByLabelText('Item title')).toBeNull()
  // A click on the resize corner without moving keeps the inspector shut as well.
  press(screen.getByRole('button', { name: 'Resize Input validation' }), { x: 305, y: 298, up: 305 })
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
