// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState, type ReactNode } from 'react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Board, Camera, Card } from '../workspace'
import { CanvasHost } from './CanvasHost'

type RecordedCall = { method: string; args: unknown[] }

class FakeContext {
  fillStyle = ''
  strokeStyle = ''
  lineWidth = 1
  font = ''
  textAlign = ''
  textBaseline = ''
  globalAlpha = 1
  lineCap = ''
  calls: RecordedCall[] = []

  private record(method: string, args: unknown[]) {
    this.calls.push({ method, args })
  }

  save() { this.record('save', []) }
  restore() { this.record('restore', []) }
  setTransform(...args: number[]) { this.record('setTransform', args) }
  translate(...args: number[]) { this.record('translate', args) }
  scale(...args: number[]) { this.record('scale', args) }
  beginPath() { this.record('beginPath', []) }
  moveTo(...args: number[]) { this.record('moveTo', args) }
  lineTo(...args: number[]) { this.record('lineTo', args) }
  bezierCurveTo(...args: number[]) { this.record('bezierCurveTo', args) }
  quadraticCurveTo(...args: number[]) { this.record('quadraticCurveTo', args) }
  arc(...args: number[]) { this.record('arc', args) }
  closePath() { this.record('closePath', []) }
  rect(...args: number[]) { this.record('rect', args) }
  fill() { this.record('fill', []) }
  stroke() { this.record('stroke', []) }
  fillRect(...args: number[]) { this.record('fillRect', args) }
  strokeRect(...args: number[]) { this.record('strokeRect', args) }
  clip() { this.record('clip', []) }
  setLineDash(...args: unknown[]) { this.record('setLineDash', args) }
  fillText(...args: unknown[]) { this.record('fillText', args) }
  measureText(text: string) {
    const size = Number(this.font.match(/(\d+(?:\.\d+)?)px/)?.[1] ?? 12)
    return { width: text.length * size * 0.5 }
  }
}

class FakeResizeObserver {
  static instances: FakeResizeObserver[] = []

  constructor(private callback: ResizeObserverCallback) {
    FakeResizeObserver.instances.push(this)
  }

  observe() {}
  unobserve() {}
  disconnect() {}

  trigger(width: number, height: number) {
    this.callback(
      [{ contentRect: { width, height } } as ResizeObserverEntry],
      this as unknown as ResizeObserver,
    )
  }
}

const originalRect = Element.prototype.getBoundingClientRect
const originalGetContext = HTMLCanvasElement.prototype.getContext
let fake: FakeContext
let rectSize = { width: 800, height: 600 }

beforeEach(() => {
  fake = new FakeContext()
  rectSize = { width: 800, height: 600 }
  FakeResizeObserver.instances = []
  HTMLCanvasElement.prototype.getContext = (() => fake) as unknown as HTMLCanvasElement['getContext']
  Element.prototype.getBoundingClientRect = function () {
    return {
      x: 0, y: 0, left: 0, top: 0,
      right: rectSize.width, bottom: rectSize.height,
      width: rectSize.width, height: rectSize.height,
      toJSON() { return this },
    } as DOMRect
  }
  Object.defineProperty(window, 'devicePixelRatio', { configurable: true, value: 2 })
  vi.stubGlobal('ResizeObserver', FakeResizeObserver)
  let rafId = 0
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    callback(0)
    return ++rafId
  })
  vi.stubGlobal('cancelAnimationFrame', vi.fn(() => {}))
})

afterEach(() => {
  cleanup()
  Element.prototype.getBoundingClientRect = originalRect
  HTMLCanvasElement.prototype.getContext = originalGetContext
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }

function makeItem(patch: Partial<Card> = {}): Card {
  return {
    id: 'n1', kind: 'card', title: 'Alpha', text: 'Body text',
    x: 104, y: 104, width: 235, height: 148, ref: null,
    versions: { ...versions }, ...patch,
  }
}

function makeBoard(items: Card[], patch: Partial<Board> = {}): Board {
  return {
    id: 'board-1', title: 'Board', kind: 'study', revision: 1,
    items, links: [], threads: [], ...patch,
  }
}

type Callbacks = {
  onCamera: ReturnType<typeof vi.fn<(camera: Camera) => void>>
  onDispatch: ReturnType<typeof vi.fn<(actions: unknown) => void>>
  onSelectionChange: ReturnType<typeof vi.fn<(ids: string[]) => void>>
  onOpenItem: ReturnType<typeof vi.fn<(id: string) => void>>
  onDuplicateRequest: ReturnType<typeof vi.fn<(ids: string[]) => void>>
  onUndoRequest: ReturnType<typeof vi.fn<() => void>>
  onRedoRequest: ReturnType<typeof vi.fn<() => void>>
  onToggleMinimap: ReturnType<typeof vi.fn<() => void>>
  ids: () => string
}

function makeCallbacks(): Callbacks {
  let count = 0
  return {
    onCamera: vi.fn<(camera: Camera) => void>(),
    onDispatch: vi.fn<(actions: unknown) => void>(),
    onSelectionChange: vi.fn<(ids: string[]) => void>(),
    onOpenItem: vi.fn<(id: string) => void>(),
    onDuplicateRequest: vi.fn<(ids: string[]) => void>(),
    onUndoRequest: vi.fn<() => void>(),
    onRedoRequest: vi.fn<() => void>(),
    onToggleMinimap: vi.fn<() => void>(),
    ids: () => `generated-${++count}`,
  }
}

function Harness({ board, callbacks, children }: {
  board: Board
  callbacks: Callbacks
  children?: ReactNode
}) {
  const [camera, setCamera] = useState<Camera>({ x: 0, y: 0, scale: 1 })
  return (
    <CanvasHost
      board={board}
      camera={camera}
      onCameraChange={next => { callbacks.onCamera(next); setCamera(next) }}
      tool="select"
      snapToGrid
      onDispatch={callbacks.onDispatch}
      onSelectionChange={callbacks.onSelectionChange}
      onOpenItem={callbacks.onOpenItem}
      onDuplicateRequest={callbacks.onDuplicateRequest}
      onUndoRequest={callbacks.onUndoRequest}
      onRedoRequest={callbacks.onRedoRequest}
      onToggleMinimap={callbacks.onToggleMinimap}
      ids={callbacks.ids}
    >
      {children}
    </CanvasHost>
  )
}

function canvas(): HTMLCanvasElement {
  return screen.getByLabelText('Board canvas') as HTMLCanvasElement
}

const texts = () => fake.calls
  .filter(call => call.method === 'fillText')
  .map(call => String(call.args[0]))

function clickNode() {
  fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 150, clientY: 150 })
  fireEvent.pointerUp(canvas(), { pointerId: 1, clientX: 150, clientY: 150 })
}

test('renders an empty board and draws through the fake context', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([])} callbacks={callbacks} />)
  expect(canvas().tabIndex).toBe(0)
  expect(canvas().getAttribute('aria-label')).toBe('Board canvas')
  expect(fake.calls.some(call => call.method === 'fillRect')).toBe(true)
})

test('renders a populated board with node titles drawn as text', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  expect(fake.calls.length).toBeGreaterThan(0)
  expect(texts()).toContain('Alpha')
  expect(texts()).toContain('Body text')
})

test('a pointer drag dispatches one move-nodes action and redraws', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 150, clientY: 150 })
  fireEvent.pointerMove(canvas(), { pointerId: 1, clientX: 182, clientY: 166 })
  const beforeUp = fake.calls.length
  fireEvent.pointerUp(canvas(), { pointerId: 1, clientX: 182, clientY: 166 })
  expect(callbacks.onDispatch).toHaveBeenCalledTimes(1)
  expect(callbacks.onDispatch).toHaveBeenCalledWith([{
    type: 'move-nodes',
    moves: [{ id: 'n1', x: 136, y: 120 }],
  }])
  expect(fake.calls.length).toBeGreaterThan(beforeUp)
})

test('a drag starting on a card handle child forwards to the controller', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks}>
    <button type="button" className="board-card-handle" aria-label="Handle"><span>Alpha</span></button>
  </Harness>)
  const handle = screen.getByLabelText('Handle')
  fireEvent.pointerDown(handle.firstChild!, { button: 0, pointerId: 1, clientX: 150, clientY: 150 })
  fireEvent.pointerMove(handle, { pointerId: 1, clientX: 182, clientY: 166 })
  fireEvent.pointerUp(handle, { pointerId: 1, clientX: 182, clientY: 166 })
  expect(callbacks.onDispatch).toHaveBeenCalledWith([{
    type: 'move-nodes',
    moves: [{ id: 'n1', x: 136, y: 120 }],
  }])
})

test('a pointer press on a non-handle overlay control starts no gesture', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks}>
    <button type="button" aria-label="Badge">Badge</button>
  </Harness>)
  const badge = screen.getByLabelText('Badge')
  fireEvent.pointerDown(badge, { button: 0, pointerId: 1, clientX: 150, clientY: 150 })
  fireEvent.pointerMove(badge, { pointerId: 1, clientX: 182, clientY: 166 })
  fireEvent.pointerUp(badge, { pointerId: 1, clientX: 182, clientY: 166 })
  expect(callbacks.onDispatch).not.toHaveBeenCalled()
  expect(callbacks.onOpenItem).not.toHaveBeenCalled()
})

test('a click with no move emits selection and open-item without dispatching', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  clickNode()
  expect(callbacks.onSelectionChange).toHaveBeenCalledWith(['n1'])
  expect(callbacks.onOpenItem).toHaveBeenCalledWith('n1')
  expect(callbacks.onDispatch).not.toHaveBeenCalled()
})

test('a ResizeObserver callback resizes the backing store by the device pixel ratio', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([])} callbacks={callbacks} />)
  expect(canvas().width).toBe(1600)
  expect(canvas().height).toBe(1200)
  const observer = FakeResizeObserver.instances.at(-1)
  expect(observer).toBeTruthy()
  act(() => observer!.trigger(400, 300))
  expect(canvas().width).toBe(800)
  expect(canvas().height).toBe(600)
  expect(canvas().style.width).toBe('400px')
  expect(canvas().style.height).toBe('300px')
})

test('ArrowRight with a selection dispatches a 16px move', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  clickNode()
  fireEvent.keyDown(canvas(), { key: 'ArrowRight' })
  expect(callbacks.onDispatch).toHaveBeenCalledWith([{
    type: 'move-nodes',
    moves: [{ id: 'n1', x: 120, y: 104 }],
  }])
})

test('duplicate, undo, redo, and minimap keys reach their intent callbacks', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  clickNode()
  fireEvent.keyDown(canvas(), { key: 'd', ctrlKey: true })
  fireEvent.keyDown(canvas(), { key: 'z', ctrlKey: true })
  fireEvent.keyDown(canvas(), { key: 'z', ctrlKey: true, shiftKey: true })
  fireEvent.keyDown(canvas(), { key: 'm' })
  expect(callbacks.onDuplicateRequest).toHaveBeenCalledWith(['n1'])
  expect(callbacks.onUndoRequest).toHaveBeenCalledTimes(1)
  expect(callbacks.onRedoRequest).toHaveBeenCalledTimes(1)
  expect(callbacks.onToggleMinimap).toHaveBeenCalledTimes(1)
  expect(callbacks.onDispatch).not.toHaveBeenCalled()
})

test('Space plus drag pans through onCameraChange', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  fireEvent.keyDown(canvas(), { key: ' ' })
  fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 100, clientY: 100 })
  fireEvent.pointerMove(canvas(), { pointerId: 1, clientX: 140, clientY: 120 })
  fireEvent.pointerUp(canvas(), { pointerId: 1, clientX: 140, clientY: 120 })
  fireEvent.keyUp(canvas(), { key: ' ' })
  expect(callbacks.onCamera).toHaveBeenLastCalledWith({ x: 40, y: 20, scale: 1 })
  expect(callbacks.onSelectionChange).not.toHaveBeenCalled()
})

test('window blur clears a held Space so the next press selects instead of panning', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  fireEvent.keyDown(canvas(), { key: ' ' })
  act(() => { window.dispatchEvent(new Event('blur')) })
  clickNode()
  expect(callbacks.onSelectionChange).toHaveBeenCalledWith(['n1'])
  expect(callbacks.onCamera).not.toHaveBeenCalledWith(
    expect.objectContaining({ x: expect.any(Number) }),
  )
})

test('keys from an input inside the wrapper are ignored', () => {
  const callbacks = makeCallbacks()
  render(
    <Harness board={makeBoard([makeItem()])} callbacks={callbacks}>
      <input aria-label="Inside wrapper" />
    </Harness>,
  )
  clickNode()
  callbacks.onDispatch.mockClear()
  callbacks.onCamera.mockClear()
  fireEvent.keyDown(screen.getByLabelText('Inside wrapper'), { key: 'ArrowRight' })
  expect(callbacks.onDispatch).not.toHaveBeenCalled()
  expect(callbacks.onCamera).not.toHaveBeenCalled()
})

test('zoom and fit keys are host-owned camera changes', () => {
  const callbacks = makeCallbacks()
  render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  fireEvent.keyDown(canvas(), { key: '+' })
  expect(callbacks.onCamera).toHaveBeenLastCalledWith({ x: -80, y: -60, scale: 1.2 })
  callbacks.onCamera.mockClear()
  fireEvent.keyDown(canvas(), { key: '0' })
  expect(callbacks.onCamera).toHaveBeenLastCalledWith(
    expect.objectContaining({ scale: 1.5 }),
  )
  const fitted = callbacks.onCamera.mock.calls.at(-1)?.[0] as Camera
  expect(fitted.x).toBeCloseTo(67.75)
  expect(fitted.y).toBeCloseTo(6)
})

test('a board update mid-gesture does not clobber the drag of the original node', () => {
  const callbacks = makeCallbacks()
  const view = render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  fireEvent.pointerDown(canvas(), { button: 0, pointerId: 1, clientX: 150, clientY: 150 })
  const external = makeBoard(
    [makeItem({ x: 500, y: 400 })],
    { revision: 2 },
  )
  view.rerender(<Harness board={external} callbacks={callbacks} />)
  fireEvent.pointerMove(canvas(), { pointerId: 1, clientX: 182, clientY: 166 })
  fireEvent.pointerUp(canvas(), { pointerId: 1, clientX: 182, clientY: 166 })
  expect(callbacks.onDispatch).toHaveBeenCalledWith([{
    type: 'move-nodes',
    moves: [{ id: 'n1', x: 136, y: 120 }],
  }])
})

test('board adoption ignores an echo of the last dispatch and adopts a differing revision', () => {
  const callbacks = makeCallbacks()
  const view = render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  clickNode()
  fireEvent.keyDown(canvas(), { key: 'ArrowRight' })
  const settledCalls = fake.calls.length

  const echo = makeBoard(
    [makeItem({ x: 120, versions: { ...versions, x: 2 } })],
    { revision: 2 },
  )
  view.rerender(<Harness board={echo} callbacks={callbacks} />)
  expect(fake.calls.length).toBe(settledCalls)
  expect(texts()).not.toContain('Remote')

  const external = makeBoard(
    [makeItem({ x: 120, title: 'Remote', versions: { ...versions, x: 2 } })],
    { revision: 3 },
  )
  view.rerender(<Harness board={external} callbacks={callbacks} />)
  expect(texts()).toContain('Remote')
  expect(fake.calls.length).toBeGreaterThan(settledCalls)
})

test('a board-id change adopts the new board unconditionally', () => {
  const callbacks = makeCallbacks()
  const view = render(<Harness board={makeBoard([makeItem()])} callbacks={callbacks} />)
  const other = makeBoard([makeItem({ title: 'Second board node' })], { id: 'board-2' })
  view.rerender(<Harness board={other} callbacks={callbacks} />)
  expect(texts()).toContain('Second board node')
})
