import { expect, test } from 'vitest'
import type { Camera } from '../workspace'
import {
  createController,
  step,
  zoomAround,
  type ControllerEvent,
  type ControllerState,
  type Effect,
} from './controller'
import { hitTest } from './hitTest'
import { createSceneState, sceneReducer, type SceneAction } from './reducer'
import type { Scene, SceneNode } from './scene'
import { DEFAULT_LAYER_ID } from './scene'

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }
const identity: Camera = { x: 0, y: 0, scale: 1 }

function makeNode(id: string, x: number, y: number, patch: Partial<SceneNode> = {}): SceneNode {
  return {
    id, kind: 'card', title: id, text: '', x, y, width: 200, height: 120, ref: null,
    layerId: DEFAULT_LAYER_ID, versions: { ...versions }, ...patch,
  }
}

function makeScene(): Scene {
  return {
    board: { id: 'board-1', title: 'Board', kind: 'study', revision: 1 },
    layers: [{ id: DEFAULT_LAYER_ID, name: 'Default' }],
    nodes: [
      makeNode('frame-1', 0, 0, { kind: 'frame', width: 700, height: 500 }),
      makeNode('a', 104, 104),
      makeNode('b', 408, 104),
      makeNode('c', 104, 304),
    ],
    connectors: [],
    threads: [],
    retiredNodeIds: [],
    retiredConnectorIds: [],
  }
}

function fixedIds() {
  let count = 0
  return { ids: () => `conn-${++count}`, count: () => count }
}

function fresh(options: { snapToGrid?: boolean } = {}) {
  const scene = makeScene()
  const injected = fixedIds()
  const state = createController(scene, identity, { snapToGrid: options.snapToGrid, ids: injected.ids })
  return { scene, injected, state }
}

const down = (x: number, y: number, extra: Partial<Extract<ControllerEvent, { type: 'pointerdown' }>> = {}): ControllerEvent =>
  ({ type: 'pointerdown', x, y, button: 0, ...extra })
const move = (x: number, y: number): ControllerEvent => ({ type: 'pointermove', x, y })
const up = (x: number, y: number): ControllerEvent => ({ type: 'pointerup', x, y })
const key = (value: string, extra: Partial<Extract<ControllerEvent, { type: 'key' }>> = {}): ControllerEvent =>
  ({ type: 'key', key: value, ...extra })

function run(initial: ControllerState, events: ControllerEvent[]): { state: ControllerState; effects: Effect[] } {
  let state = initial
  const effects: Effect[] = []
  for (const event of events) {
    const result = step(state, event)
    state = result.state
    effects.push(...result.effects)
  }
  return { state, effects }
}

function dispatches(effects: Effect[]): SceneAction[] {
  return effects.flatMap(effect => effect.type === 'dispatch' ? [effect.action] : [])
}

function node(state: ControllerState, id: string): SceneNode {
  const found = state.sceneState.scene.nodes.find(candidate => candidate.id === id)
  if (!found) throw new Error(`missing node ${id}`)
  return found
}

function clickSelect(state: ControllerState, x: number, y: number): ControllerState {
  return run(state, [down(x, y), up(x, y)]).state
}

test('click selects a node, hovers it, and opens it without moving it', () => {
  const { state: initial } = fresh()
  const hovered = run(initial, [move(204, 164)])
  expect(hovered.state.hoverId).toBe('a')
  expect(run(hovered.state, [move(900, 700)]).state.hoverId).toBeNull()

  const { state, effects } = run(initial, [down(204, 164), up(204, 164)])
  expect(state.selection).toEqual(['a'])
  expect(state.gesture).toBeNull()
  expect(effects).toContainEqual({ type: 'selection-changed', selection: ['a'] })
  expect(effects).toContainEqual({ type: 'open-item', id: 'a' })
  expect(node(state, 'a').x).toBe(104)
  expect(node(state, 'a').y).toBe(104)
  expect(dispatches(effects)).toEqual([])
})

test('shift-click toggles selection without starting a drag', () => {
  const { state: initial } = fresh()
  let state = clickSelect(initial, 204, 164)
  state = run(state, [down(204, 164, { shiftKey: true })]).state
  expect(state.selection).toEqual([])
  expect(state.gesture).toBeNull()
  state = run(state, [down(508, 164, { shiftKey: true })]).state
  expect(state.selection).toEqual(['b'])
  state = run(state, [down(508, 164, { shiftKey: true }), up(508, 164)]).state
  expect(state.selection).toEqual([])
  expect(node(state, 'b').x).toBe(408)
})

test('dragging a node previews offsets live and commits once on pointerup', () => {
  const { scene, state: initial } = fresh()
  const pressed = run(initial, [down(204, 164), move(228, 180)])
  expect(pressed.state.gesture?.kind).toBe('drag-nodes')
  expect(pressed.effects).toContainEqual({
    type: 'preview',
    preview: { kind: 'drag', offsets: [{ id: 'a', dx: 24, dy: 16 }] },
  })
  expect(dispatches(pressed.effects)).toEqual([])

  const { state, effects } = run(pressed.state, [up(228, 180)])
  expect(state.gesture).toBeNull()
  expect(dispatches(effects)).toEqual([{
    type: 'move-nodes',
    moves: [{ id: 'a', x: 128, y: 120 }],
  }])
  expect(node(state, 'a').x).toBe(128)
  expect(node(state, 'a').y).toBe(120)

  const folded = dispatches([...pressed.effects, ...effects])
    .reduce(sceneReducer, createSceneState(scene))
  expect(folded.scene).toEqual(state.sceneState.scene)
})

test('grid snap engages the lead node when on and rounds when off', () => {
  const snapped = fresh()
  const on = run(snapped.state, [down(204, 164), move(217, 171), up(217, 171)])
  expect(node(on.state, 'a').x).toBe(120)
  expect(node(on.state, 'a').y).toBe(112)

  const unsnapped = fresh({ snapToGrid: false })
  const off = run(unsnapped.state, [down(204, 164), move(217, 171), up(217, 171)])
  expect(node(off.state, 'a').x).toBe(117)
  expect(node(off.state, 'a').y).toBe(111)

  const toggled = run(off.state, [key('g')])
  expect(toggled.state.snapToGrid).toBe(true)
})

test('a selected group drags together with the pressed node as lead', () => {
  const { state: initial } = fresh()
  let state = clickSelect(initial, 204, 164)
  state = run(state, [down(508, 164, { shiftKey: true })]).state
  expect(state.selection).toEqual(['a', 'b'])

  const { state: dragged, effects } = run(state, [down(204, 164), move(228, 180), up(228, 180)])
  expect(dispatches(effects)).toEqual([{
    type: 'move-nodes',
    moves: [
      { id: 'a', x: 128, y: 120 },
      { id: 'b', x: 432, y: 120 },
    ],
  }])
  expect(node(dragged, 'b').x).toBe(432)
  expect(node(dragged, 'c').x).toBe(104)
})

test('marquee selects nodes in the rect, excludes frames, and shift adds', () => {
  const { state: initial } = fresh()
  const plain = run(initial, [down(900, 700), move(50, 50), up(50, 50)])
  expect(plain.state.selection).toEqual(['a', 'b', 'c'])
  expect(plain.effects).toContainEqual({
    type: 'preview',
    preview: { kind: 'marquee', rect: { x: 50, y: 50, width: 850, height: 650 } },
  })

  let state = clickSelect(initial, 204, 364)
  expect(state.selection).toEqual(['c'])
  const added = run(state, [down(900, 700, { shiftKey: true }), move(50, 50), up(50, 50)])
  expect(added.state.selection).toEqual(['c', 'a', 'b'])
})

test('a marquee click with no movement clears the selection', () => {
  const { state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)
  const { state, effects } = run(selected, [down(900, 700), up(900, 700)])
  expect(state.selection).toEqual([])
  expect(effects).toContainEqual({ type: 'selection-changed', selection: [] })
})

test('space held pans from anywhere and releasing space restores the tool', () => {
  const { state: initial } = fresh()
  const held = run(initial, [key(' '), down(204, 164)])
  expect(held.state.spaceHeld).toBe(true)
  expect(held.state.gesture?.kind).toBe('pan')
  const panned = run(held.state, [move(234, 174), up(234, 174)])
  expect(panned.state.camera).toEqual({ x: 30, y: 10, scale: 1 })
  expect(panned.state.selection).toEqual([])
  expect(run(panned.state, [key(' ', { phase: 'up' })]).state.spaceHeld).toBe(false)
})

test('pan tool and middle button pan without changing selection', () => {
  const { state: initial } = fresh()
  const tooled = run(initial, [key('h'), down(204, 164), move(224, 184), up(224, 184)])
  expect(tooled.state.tool).toBe('pan')
  expect(tooled.state.camera).toEqual({ x: 20, y: 20, scale: 1 })
  expect(tooled.state.selection).toEqual([])

  const middle = run(initial, [down(900, 700, { button: 1 }), move(880, 680), up(880, 680)])
  expect(middle.state.camera).toEqual({ x: -20, y: -20, scale: 1 })
})

test('a port point starts a connection in connect tool and a drag in select tool', () => {
  const { scene, state: initial } = fresh()
  const point = { x: 304, y: 164 }
  expect(hitTest(scene, identity, point)).toEqual({ type: 'port', nodeId: 'a', side: 'right' })

  const selected = run(initial, [down(point.x, point.y)])
  expect(selected.state.gesture).toMatchObject({ kind: 'drag-nodes', leadId: 'a' })

  const connecting = run(initial, [key('c'), down(point.x, point.y)])
  expect(connecting.state.gesture).toMatchObject({
    kind: 'connect',
    fromId: 'a',
    fromSide: 'right',
    hoverPort: { nodeId: 'a', side: 'right' },
  })
})

test('connect drag previews a routed path and commits with an injected id', () => {
  const { injected, state: initial } = fresh()
  const started = run(initial, [key('c'), down(304, 164), move(408, 164)])
  const preview = started.effects.filter(effect => effect.type === 'preview' && effect.preview.kind === 'connect').at(-1)
  expect(preview).toMatchObject({
    type: 'preview',
    preview: {
      kind: 'connect',
      hoverPort: { nodeId: 'b', side: 'left' },
      routed: { source: { x: 304, y: 164 }, target: { x: 408, y: 164 } },
    },
  })

  const { state, effects } = run(started.state, [up(408, 164)])
  expect(dispatches(effects)).toEqual([{
    type: 'add-connector',
    connector: {
      id: 'conn-1',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'b', side: 'left' },
      label: '',
    },
  }])
  expect(state.sceneState.scene.connectors).toHaveLength(1)
  expect(state.gesture).toBeNull()
  expect(injected.count()).toBe(1)
})

test('dropping a connection on empty canvas or on its own node cancels it', () => {
  const { injected, state: initial } = fresh()
  const empty = run(initial, [key('c'), down(304, 164), move(900, 700), up(900, 700)])
  expect(empty.state.gesture).toBeNull()
  expect(empty.state.sceneState.scene.connectors).toEqual([])
  expect(dispatches(empty.effects)).toEqual([])
  expect(empty.effects.at(-1)).toEqual({ type: 'preview', preview: { kind: 'none' } })

  const self = run(initial, [key('c'), down(304, 164), up(204, 104)])
  expect(self.state.sceneState.scene.connectors).toEqual([])
  expect(dispatches(self.effects)).toEqual([])
  expect(injected.count()).toBe(0)
})

test('the resize grip resizes the single selection and clamps through resizePatch', () => {
  const { state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)
  const pressed = run(selected, [down(289, 209)])
  expect(pressed.state.gesture).toMatchObject({
    kind: 'resize',
    id: 'a',
    original: { width: 200, height: 120 },
  })

  const shrunk = run(pressed.state, [move(189, 149)])
  expect(shrunk.effects).toContainEqual({
    type: 'preview',
    preview: { kind: 'resize', id: 'a', width: 160, height: 104 },
  })
  const { state, effects } = run(shrunk.state, [up(189, 149)])
  expect(dispatches(effects)).toEqual([{ type: 'resize-node', id: 'a', width: 160, height: 104 }])
  expect(node(state, 'a').width).toBe(160)
  expect(node(state, 'a').height).toBe(104)
})

test('resize preview snaps grown sizes to the grid', () => {
  const { state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)
  const { effects } = run(selected, [down(289, 209), move(319, 239)])
  expect(effects).toContainEqual({
    type: 'preview',
    preview: { kind: 'resize', id: 'a', width: 232, height: 152 },
  })
})

test('escape cancels the gesture first and clears selection on the second press', () => {
  const { state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)
  const dragging = run(selected, [down(204, 164), move(228, 180)])
  expect(dragging.state.gesture?.kind).toBe('drag-nodes')

  const cancelled = run(dragging.state, [key('Escape')])
  expect(cancelled.state.gesture).toBeNull()
  expect(cancelled.state.selection).toEqual(['a'])
  expect(node(cancelled.state, 'a').x).toBe(104)
  expect(cancelled.effects).toContainEqual({ type: 'preview', preview: { kind: 'none' } })

  const cleared = run(cancelled.state, [key('h'), key('Escape')])
  expect(cleared.state.selection).toEqual([])
  expect(cleared.state.tool).toBe('select')
  expect(cleared.effects).toContainEqual({ type: 'selection-changed', selection: [] })
})

test('arrows nudge the selection by 16 or 48 and pan the camera when empty', () => {
  const { state: initial } = fresh()
  let state = clickSelect(initial, 204, 164)
  state = run(state, [down(508, 164, { shiftKey: true })]).state

  const nudged = run(state, [key('ArrowRight')])
  expect(dispatches(nudged.effects)).toEqual([{
    type: 'move-nodes',
    moves: [
      { id: 'a', x: 120, y: 104 },
      { id: 'b', x: 424, y: 104 },
    ],
  }])
  const shifted = run(nudged.state, [key('ArrowDown', { shiftKey: true })])
  expect(node(shifted.state, 'a').y).toBe(152)
  expect(node(shifted.state, 'b').y).toBe(152)

  const panned = run(initial, [key('ArrowLeft'), key('ArrowUp', { shiftKey: true })])
  expect(panned.state.camera).toEqual({ x: 40, y: 120, scale: 1 })
  expect(dispatches(panned.effects)).toEqual([])
})

test('duplicate, undo, redo and minimap keys emit host intents only', () => {
  const { state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)

  const duplicated = run(selected, [key('d', { ctrlKey: true })])
  expect(duplicated.effects).toEqual([{ type: 'duplicate-request', ids: ['a'] }])
  expect(dispatches(duplicated.effects)).toEqual([])

  expect(run(selected, [key('d')]).effects).toEqual([])
  expect(run(selected, [key('z', { metaKey: true })]).effects).toEqual([{ type: 'undo-request' }])
  expect(run(selected, [key('z', { ctrlKey: true, shiftKey: true })]).effects).toEqual([{ type: 'redo-request' }])
  expect(run(selected, [key('y', { ctrlKey: true })]).effects).toEqual([{ type: 'redo-request' }])
  expect(run(selected, [key('m')]).effects).toEqual([{ type: 'toggle-minimap' }])
  expect(run(initial, [key('d', { ctrlKey: true })]).effects).toEqual([])
})

test('v, h and c switch tools', () => {
  const { state: initial } = fresh()
  expect(run(initial, [key('h')]).state.tool).toBe('pan')
  expect(run(initial, [key('c')]).state.tool).toBe('connect')
  expect(run(initial, [key('h'), key('v')]).state.tool).toBe('select')
})

test('pointercancel discards the gesture without committing anything', () => {
  const { injected, state: initial } = fresh()
  const selected = clickSelect(initial, 204, 164)
  const cancelled = run(selected, [down(204, 164), move(228, 180), { type: 'pointercancel' }, up(228, 180)])
  expect(cancelled.state.gesture).toBeNull()
  expect(cancelled.state.selection).toEqual(['a'])
  expect(node(cancelled.state, 'a').x).toBe(104)
  expect(dispatches(cancelled.effects)).toEqual([])
  expect(cancelled.effects).toContainEqual({ type: 'preview', preview: { kind: 'none' } })

  const connectCancelled = run(initial, [key('c'), down(304, 164), move(408, 164), { type: 'pointercancel' }])
  expect(connectCancelled.state.sceneState.scene.connectors).toEqual([])
  expect(injected.count()).toBe(0)
})

test('zoomAround is re-exported for the host wheel handler', () => {
  expect(zoomAround({ x: 0, y: 0, scale: 1 }, 2, 100, 100)).toEqual({ x: -100, y: -100, scale: 2 })
})
