import {
  marqueeRect,
  resizePatch,
  routeToPoint,
  screenToWorld,
  snapMoveDelta,
  type Point,
  type Rect,
} from '../boardEngine'
import type { Camera, Tool } from '../workspace'
import { hitTest, nodesInRect, portAt } from './hitTest'
import { createSceneState, sceneReducer, type SceneAction, type SceneState } from './reducer'
import { anchorPoint, RESIZE_GRIP_RADIUS, routeConnector, type RoutedConnector } from './render'
import type { AnchorSide, Scene, SceneNode } from './scene'

export { zoomAround } from '../boardEngine'

export type PortRef = { nodeId: string; side: AnchorSide }

export type Gesture =
  | { kind: 'pan'; startScreen: Point; startCamera: Camera }
  | { kind: 'drag-nodes'; startWorld: Point; originals: Map<string, { x: number; y: number }>; leadId: string; moved: boolean }
  | { kind: 'marquee'; startWorld: Point; currentWorld: Point; additive: boolean; moved: boolean }
  | { kind: 'connect'; fromId: string; fromSide: AnchorSide; currentWorld: Point; hoverPort: PortRef | null }
  | { kind: 'resize'; id: string; startWorld: Point; original: { width: number; height: number }; moved: boolean }

export type ControllerState = {
  sceneState: SceneState
  camera: Camera
  selection: string[]
  tool: Tool
  gesture: Gesture | null
  spaceHeld: boolean
  hoverId: string | null
  snapToGrid: boolean
  ids: () => string
}

export type ControllerOptions = {
  snapToGrid?: boolean
  ids?: () => string
}

export type Preview =
  | { kind: 'none' }
  | { kind: 'drag'; offsets: { id: string; dx: number; dy: number }[] }
  | { kind: 'marquee'; rect: Rect }
  | { kind: 'resize'; id: string; width: number; height: number }
  | {
      kind: 'connect'
      fromId: string
      fromSide: AnchorSide
      currentWorld: Point
      hoverPort: PortRef | null
      routed: RoutedConnector | null
      path: string
    }

export type Effect =
  | { type: 'dispatch'; action: SceneAction }
  | { type: 'selection-changed'; selection: string[] }
  | { type: 'preview'; preview: Preview }
  | { type: 'duplicate-request'; ids: string[] }
  | { type: 'undo-request' }
  | { type: 'redo-request' }
  | { type: 'open-item'; id: string }
  | { type: 'toggle-minimap' }

export type ControllerEvent =
  | { type: 'pointerdown'; x: number; y: number; button: number; shiftKey?: boolean; metaKey?: boolean; ctrlKey?: boolean }
  | { type: 'pointermove'; x: number; y: number; buttons?: number }
  | { type: 'pointerup'; x: number; y: number }
  | { type: 'pointercancel' }
  | { type: 'key'; key: string; shiftKey?: boolean; metaKey?: boolean; ctrlKey?: boolean; repeat?: boolean; phase?: 'down' | 'up' }

export type StepResult = { state: ControllerState; effects: Effect[] }

export function createController(scene: Scene, camera: Camera, options: ControllerOptions = {}): ControllerState {
  return {
    sceneState: createSceneState(scene),
    camera: { ...camera },
    selection: [],
    tool: 'select',
    gesture: null,
    spaceHeld: false,
    hoverId: null,
    snapToGrid: options.snapToGrid ?? true,
    ids: options.ids ?? (() => globalThis.crypto.randomUUID()),
  }
}

const CLICK_MANHATTAN_PX = 4

function nodeById(state: ControllerState, id: string): SceneNode | undefined {
  return state.sceneState.scene.nodes.find(node => node.id === id)
}

function sameSelection(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index])
}

function withSelection(state: ControllerState, selection: string[], effects: Effect[]): ControllerState {
  if (sameSelection(state.selection, selection)) return state
  effects.push({ type: 'selection-changed', selection: [...selection] })
  return { ...state, selection: [...selection] }
}

function withDispatch(state: ControllerState, action: SceneAction, effects: Effect[]): ControllerState {
  const sceneState = sceneReducer(state.sceneState, action)
  if (sceneState === state.sceneState) return state
  effects.push({ type: 'dispatch', action })
  return { ...state, sceneState }
}

function hoverForHit(hit: ReturnType<typeof hitTest>): string | null {
  if (hit.type === 'node' || hit.type === 'port' || hit.type === 'frame') return hit.nodeId
  return null
}

function withHover(state: ControllerState, scene: Scene, x: number, y: number): ControllerState {
  const hoverId = hoverForHit(hitTest(scene, state.camera, { x, y }))
  return hoverId === state.hoverId ? state : { ...state, hoverId }
}

function nearestSide(node: SceneNode, world: Point): AnchorSide {
  let best: AnchorSide = 'top'
  let bestDistance = Infinity
  for (const side of ['top', 'right', 'bottom', 'left'] as const) {
    const anchor = anchorPoint(node, side)
    const distance = Math.hypot(world.x - anchor.x, world.y - anchor.y)
    if (distance < bestDistance) {
      bestDistance = distance
      best = side
    }
  }
  return best
}

function beyondClick(state: ControllerState, startWorld: Point, currentWorld: Point): boolean {
  const manhattanWorld = Math.abs(currentWorld.x - startWorld.x) + Math.abs(currentWorld.y - startWorld.y)
  return manhattanWorld * state.camera.scale >= CLICK_MANHATTAN_PX
}

function previewNone(effects: Effect[]): void {
  effects.push({ type: 'preview', preview: { kind: 'none' } })
}

function hasPreview(gesture: Gesture): boolean {
  return gesture.kind !== 'pan'
}

function connectPreview(state: ControllerState, gesture: Extract<Gesture, { kind: 'connect' }>): Preview {
  const fromNode = nodeById(state, gesture.fromId)
  const hoverNode = gesture.hoverPort ? nodeById(state, gesture.hoverPort.nodeId) : undefined
  const routed = fromNode && hoverNode && gesture.hoverPort
    ? routeConnector(fromNode, hoverNode, gesture.fromSide, gesture.hoverPort.side)
    : null
  return {
    kind: 'connect',
    fromId: gesture.fromId,
    fromSide: gesture.fromSide,
    currentWorld: gesture.currentWorld,
    hoverPort: gesture.hoverPort,
    routed,
    path: routed ? routed.path : fromNode ? routeToPoint(fromNode, gesture.currentWorld) : '',
  }
}

function dragDelta(state: ControllerState, gesture: Extract<Gesture, { kind: 'drag-nodes' }>, currentWorld: Point) {
  const lead = nodeById(state, gesture.leadId)
  const leadOriginal = gesture.originals.get(gesture.leadId)
  if (!lead || !leadOriginal) return { dx: 0, dy: 0 }
  const leadBox = { x: leadOriginal.x, y: leadOriginal.y, width: lead.width, height: lead.height }
  return snapMoveDelta(
    leadBox,
    currentWorld.x - gesture.startWorld.x,
    currentWorld.y - gesture.startWorld.y,
    state.snapToGrid,
  )
}

function dragOffsets(gesture: Extract<Gesture, { kind: 'drag-nodes' }>, delta: { dx: number; dy: number }) {
  return [...gesture.originals.keys()].map(id => ({ id, dx: delta.dx, dy: delta.dy }))
}

function settledMoves(gesture: Extract<Gesture, { kind: 'drag-nodes' }>, delta: { dx: number; dy: number }) {
  const moves: { id: string; x: number; y: number }[] = []
  for (const [id, original] of gesture.originals) {
    const x = Math.round(original.x + delta.dx)
    const y = Math.round(original.y + delta.dy)
    if (x !== original.x || y !== original.y) moves.push({ id, x, y })
  }
  return moves
}

function gripNodeId(state: ControllerState, world: Point): string | null {
  if (state.selection.length !== 1) return null
  const node = nodeById(state, state.selection[0])
  if (!node || node.kind === 'frame') return null
  const centre = { x: node.x + node.width - 15, y: node.y + node.height - 15 }
  return Math.hypot(world.x - centre.x, world.y - centre.y) <= RESIZE_GRIP_RADIUS ? node.id : null
}

function resizeSize(state: ControllerState, gesture: Extract<Gesture, { kind: 'resize' }>, currentWorld: Point) {
  const node = nodeById(state, gesture.id)
  const box = node
    ? { x: node.x, y: node.y, width: gesture.original.width, height: gesture.original.height }
    : { x: 0, y: 0, width: gesture.original.width, height: gesture.original.height }
  return resizePatch(
    box,
    currentWorld.x - gesture.startWorld.x,
    currentWorld.y - gesture.startWorld.y,
    state.snapToGrid,
  )
}

function pointerdown(state: ControllerState, event: Extract<ControllerEvent, { type: 'pointerdown' }>, effects: Effect[]): ControllerState {
  if (state.gesture || (event.button !== 0 && event.button !== 1)) return state
  const scene = state.sceneState.scene
  const world = screenToWorld(state.camera, event.x, event.y)
  const hit = hitTest(scene, state.camera, { x: event.x, y: event.y })
  let next = withHover(state, scene, event.x, event.y)

  if (event.button === 1) {
    return { ...next, gesture: { kind: 'pan', startScreen: { x: event.x, y: event.y }, startCamera: next.camera } }
  }

  if (next.tool === 'connect') {
    if (hit.type !== 'port' && hit.type !== 'node' && hit.type !== 'frame') return next
    const fromNode = nodeById(next, hit.nodeId)
    if (!fromNode) return next
    const gesture: Gesture = {
      kind: 'connect',
      fromId: hit.nodeId,
      fromSide: hit.type === 'port' ? hit.side : nearestSide(fromNode, world),
      currentWorld: world,
      hoverPort: hit.type === 'port' ? { nodeId: hit.nodeId, side: hit.side } : null,
    }
    effects.push({ type: 'preview', preview: connectPreview(next, gesture) })
    return { ...next, gesture }
  }

  if (next.tool === 'select') {
    const gripId = gripNodeId(next, world)
    if (gripId) {
      const node = nodeById(next, gripId)
      if (node) {
        return {
          ...next,
          gesture: {
            kind: 'resize',
            id: gripId,
            startWorld: world,
            original: { width: node.width, height: node.height },
            moved: false,
          },
        }
      }
    }
  }

  if (next.tool === 'pan' || next.spaceHeld) {
    return { ...next, gesture: { kind: 'pan', startScreen: { x: event.x, y: event.y }, startCamera: next.camera } }
  }

  if (next.tool !== 'select') return next

  if (hit.type === 'port' || hit.type === 'node' || hit.type === 'frame') {
    const nodeId = hit.nodeId
    if (event.shiftKey || event.metaKey || event.ctrlKey) {
      const toggled = next.selection.includes(nodeId)
        ? next.selection.filter(id => id !== nodeId)
        : [...next.selection, nodeId]
      return withSelection(next, toggled, effects)
    }
    const grouped = next.selection.includes(nodeId) && next.selection.length > 0
    const dragIds = grouped
      ? [nodeId, ...next.selection.filter(id => id !== nodeId)]
      : [nodeId]
    const originals = new Map<string, { x: number; y: number }>()
    for (const id of dragIds) {
      const node = nodeById(next, id)
      if (node) originals.set(id, { x: node.x, y: node.y })
    }
    if (!originals.size) return next
    next = grouped ? next : withSelection(next, [nodeId], effects)
    return {
      ...next,
      gesture: { kind: 'drag-nodes', startWorld: world, originals, leadId: nodeId, moved: false },
    }
  }

  return {
    ...next,
    gesture: {
      kind: 'marquee',
      startWorld: world,
      currentWorld: world,
      additive: Boolean(event.shiftKey),
      moved: false,
    },
  }
}

function pointermove(state: ControllerState, event: Extract<ControllerEvent, { type: 'pointermove' }>, effects: Effect[]): ControllerState {
  const scene = state.sceneState.scene
  let next = withHover(state, scene, event.x, event.y)
  const gesture = next.gesture
  if (!gesture) return next
  const world = screenToWorld(next.camera, event.x, event.y)

  if (gesture.kind === 'pan') {
    return {
      ...next,
      camera: {
        ...gesture.startCamera,
        x: gesture.startCamera.x + event.x - gesture.startScreen.x,
        y: gesture.startCamera.y + event.y - gesture.startScreen.y,
      },
    }
  }
  if (gesture.kind === 'drag-nodes') {
    const delta = dragDelta(next, gesture, world)
    const updated: Gesture = { ...gesture, moved: gesture.moved || beyondClick(next, gesture.startWorld, world) }
    effects.push({ type: 'preview', preview: { kind: 'drag', offsets: dragOffsets(gesture, delta) } })
    return { ...next, gesture: updated }
  }
  if (gesture.kind === 'marquee') {
    const updated: Gesture = {
      ...gesture,
      currentWorld: world,
      moved: gesture.moved || beyondClick(next, gesture.startWorld, world),
    }
    effects.push({ type: 'preview', preview: { kind: 'marquee', rect: marqueeRect(gesture.startWorld, world) } })
    return { ...next, gesture: updated }
  }
  if (gesture.kind === 'connect') {
    const updated: Gesture = {
      ...gesture,
      currentWorld: world,
      hoverPort: portAt(scene, next.camera, { x: event.x, y: event.y }),
    }
    effects.push({ type: 'preview', preview: connectPreview(next, updated) })
    return { ...next, gesture: updated }
  }
  const size = resizeSize(next, gesture, world)
  const updated: Gesture = { ...gesture, moved: gesture.moved || beyondClick(next, gesture.startWorld, world) }
  effects.push({ type: 'preview', preview: { kind: 'resize', id: gesture.id, width: size.width, height: size.height } })
  return { ...next, gesture: updated }
}

function pointerup(state: ControllerState, event: Extract<ControllerEvent, { type: 'pointerup' }>, effects: Effect[]): ControllerState {
  const gesture = state.gesture
  if (!gesture) return state
  const scene = state.sceneState.scene
  const world = screenToWorld(state.camera, event.x, event.y)
  let next: ControllerState = { ...state, gesture: null }

  if (gesture.kind === 'pan') return next

  if (gesture.kind === 'drag-nodes') {
    const moved = gesture.moved || beyondClick(state, gesture.startWorld, world)
    if (!moved) {
      effects.push({ type: 'open-item', id: gesture.leadId })
    } else {
      const moves = settledMoves(gesture, dragDelta(state, gesture, world))
      if (moves.length) next = withDispatch(next, { type: 'move-nodes', moves }, effects)
    }
    previewNone(effects)
    return next
  }

  if (gesture.kind === 'marquee') {
    const moved = gesture.moved || beyondClick(state, gesture.startWorld, world)
    const rect = marqueeRect(gesture.startWorld, world)
    if (moved && rect.width > 0 && rect.height > 0) {
      const ids = nodesInRect(scene, rect).map(node => node.id)
      const selection = gesture.additive
        ? [...next.selection, ...ids.filter(id => !next.selection.includes(id))]
        : ids
      next = withSelection(next, selection, effects)
    } else if (!gesture.additive) {
      next = withSelection(next, [], effects)
    }
    previewNone(effects)
    return next
  }

  if (gesture.kind === 'connect') {
    const hit = hitTest(scene, state.camera, { x: event.x, y: event.y })
    let target: PortRef | null = null
    if (hit.type === 'port') {
      target = { nodeId: hit.nodeId, side: hit.side }
    } else if (hit.type === 'node' || hit.type === 'frame') {
      const node = nodeById(state, hit.nodeId)
      if (node) target = { nodeId: hit.nodeId, side: nearestSide(node, world) }
    }
    if (target && target.nodeId !== gesture.fromId) {
      next = withDispatch(next, {
        type: 'add-connector',
        connector: {
          id: next.ids(),
          from: { kind: 'node', nodeId: gesture.fromId, side: gesture.fromSide },
          to: { kind: 'node', nodeId: target.nodeId, side: target.side },
          label: '',
        },
      }, effects)
    }
    previewNone(effects)
    return next
  }

  const moved = gesture.moved || beyondClick(state, gesture.startWorld, world)
  if (moved) {
    const size = resizeSize(state, gesture, world)
    if (size.width !== gesture.original.width || size.height !== gesture.original.height) {
      next = withDispatch(next, { type: 'resize-node', id: gesture.id, width: size.width, height: size.height }, effects)
    }
  }
  previewNone(effects)
  return next
}

function pointercancel(state: ControllerState, effects: Effect[]): ControllerState {
  if (!state.gesture) return state
  if (hasPreview(state.gesture)) previewNone(effects)
  return { ...state, gesture: null }
}

function keydown(state: ControllerState, event: Extract<ControllerEvent, { type: 'key' }>, effects: Effect[]): ControllerState {
  if (event.key === ' ' || event.key === 'Space') {
    return event.repeat ? state : { ...state, spaceHeld: true }
  }
  if (event.key === 'Escape') {
    if (state.gesture) return pointercancel(state, effects)
    const cleared = withSelection(state, [], effects)
    return cleared.tool === 'select' ? cleared : { ...cleared, tool: 'select' }
  }
  if (state.gesture) return state

  const modified = Boolean(event.metaKey || event.ctrlKey)
  const key = event.key.toLowerCase()
  if (modified) {
    if (key === 'd') {
      if (!event.repeat && state.selection.length) {
        effects.push({ type: 'duplicate-request', ids: [...state.selection] })
      }
    } else if (key === 'z') {
      effects.push({ type: event.shiftKey ? 'redo-request' : 'undo-request' })
    } else if (key === 'y') {
      effects.push({ type: 'redo-request' })
    }
    return state
  }

  const arrow = {
    ArrowLeft: { dx: -1, dy: 0, panX: 1, panY: 0 },
    ArrowRight: { dx: 1, dy: 0, panX: -1, panY: 0 },
    ArrowUp: { dx: 0, dy: -1, panX: 0, panY: 1 },
    ArrowDown: { dx: 0, dy: 1, panX: 0, panY: -1 },
  }[event.key]
  if (arrow) {
    if (state.selection.length) {
      const step = event.shiftKey ? 48 : 16
      const moves = state.selection.flatMap(id => {
        const node = nodeById(state, id)
        return node ? [{ id, x: node.x + step * arrow.dx, y: node.y + step * arrow.dy }] : []
      })
      return moves.length ? withDispatch(state, { type: 'move-nodes', moves }, effects) : state
    }
    const step = event.shiftKey ? 120 : 40
    return {
      ...state,
      camera: { ...state.camera, x: state.camera.x + step * arrow.panX, y: state.camera.y + step * arrow.panY },
    }
  }

  if (key === 'v') return { ...state, tool: 'select' }
  if (key === 'h') return { ...state, tool: 'pan' }
  if (key === 'c') return { ...state, tool: 'connect' }
  if (key === 'g') return { ...state, snapToGrid: !state.snapToGrid }
  if (key === 'm') effects.push({ type: 'toggle-minimap' })
  return state
}

export function step(state: ControllerState, event: ControllerEvent): StepResult {
  const effects: Effect[] = []
  let next = state
  if (event.type === 'pointerdown') next = pointerdown(state, event, effects)
  else if (event.type === 'pointermove') next = pointermove(state, event, effects)
  else if (event.type === 'pointerup') next = pointerup(state, event, effects)
  else if (event.type === 'pointercancel') next = pointercancel(state, effects)
  else if (event.phase === 'up') {
    if (event.key === ' ' || event.key === 'Space') next = { ...state, spaceHeld: false }
  } else next = keydown(state, event, effects)
  return { state: next, effects }
}
