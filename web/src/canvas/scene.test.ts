import { expect, test } from 'vitest'
import type { Board, Card } from '../workspace'
import { boardFromScene, DEFAULT_LAYER_ID, sceneFromBoard } from './scene'
import type { Scene, SceneNode } from './scene'
import { createSceneState, sceneReducer } from './reducer'
import type { SceneAction, SceneState } from './reducer'

const fieldVersions = { title: 3, text: 3, x: 3, y: 3, width: 3, height: 3, ref: 3 }

const card = (
  id: string, title: string, x: number, y: number,
  kind: Card['kind'] = 'card', patch: Partial<Card> = {},
): Card => ({
  id, kind, title, text: `${title} text`, x, y, width: 235, height: 148, ref: null,
  versions: { ...fieldVersions }, ...patch,
})

const sceneNode = (id: string, title: string, x: number, y: number, layerId = DEFAULT_LAYER_ID): SceneNode => ({
  ...card(id, title, x, y),
  layerId,
})

const sampleBoard = (): Board => ({
  id: 'board-1',
  title: 'Master',
  kind: 'master',
  revision: 3,
  review_status: { id: 'review-1', title: 'Board review', status: 'open' },
  items: [
    card('a', 'Input validation', 70, 150, 'note'),
    card('b', 'Second card', 420, 150),
    card('c', 'Below card', 70, 400, 'mermaid'),
    card('frame-1', 'Frame', -100, -100, 'frame', { width: 800, height: 600 }),
  ],
  links: [
    { id: 'link-1', from: 'a', to: 'b', label: 'feeds' },
    { id: 'link-2', from: 'a', to: 'c', label: 'down' },
  ],
  threads: [
    {
      id: 'thread-1', item_id: 'a', resolved: false,
      comments: [{
        id: 'comment-1', body: 'Check this',
        actor: { id: 'actor-1', role: 'editor', verified: true },
        created_at: '2026-01-01T00:00:00Z',
      }],
    },
    { id: 'thread-2', item_id: 'b', resolved: true, comments: [] },
  ],
})

const sampleState = (): SceneState => createSceneState(sceneFromBoard(sampleBoard()))

const nodeById = (scene: Scene, id: string) => scene.nodes.find(node => node.id === id)

function assertInvariant(scene: Scene) {
  const nodeIds = scene.nodes.map(node => node.id)
  const connectorIds = scene.connectors.map(connector => connector.id)
  const layerIds = scene.layers.map(layer => layer.id)
  expect(new Set(nodeIds).size).toBe(nodeIds.length)
  expect(new Set(connectorIds).size).toBe(connectorIds.length)
  expect(new Set(layerIds).size).toBe(layerIds.length)
  expect(nodeIds.filter(id => scene.retiredNodeIds.includes(id))).toEqual([])
  expect(connectorIds.filter(id => scene.retiredConnectorIds.includes(id))).toEqual([])
  for (const connector of scene.connectors) {
    for (const endpoint of [connector.from, connector.to]) {
      if (endpoint.kind === 'node') expect(nodeIds).toContain(endpoint.nodeId)
    }
  }
  for (const node of scene.nodes) expect(layerIds).toContain(node.layerId)
  const knownItems = new Set([...nodeIds, ...scene.retiredNodeIds])
  for (const thread of scene.threads) expect(knownItems.has(thread.item_id)).toBe(true)
}

test('sceneFromBoard keeps every board field on one default layer with facing anchor sides', () => {
  const board = sampleBoard()
  const scene = sceneFromBoard(board)
  expect(scene.board).toEqual({
    id: board.id, title: board.title, kind: board.kind, revision: board.revision,
    review_status: board.review_status,
  })
  expect(scene.layers).toEqual([{ id: DEFAULT_LAYER_ID, name: 'Default' }])
  expect(scene.nodes.map(node => node.id)).toEqual(['a', 'b', 'c', 'frame-1'])
  expect(scene.nodes[0]).toEqual({ ...board.items[0], layerId: DEFAULT_LAYER_ID })
  expect(scene.nodes.map(node => node.kind)).toEqual(['note', 'card', 'mermaid', 'frame'])
  expect(scene.connectors).toEqual([
    {
      id: 'link-1', label: 'feeds',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'b', side: 'left' },
    },
    {
      id: 'link-2', label: 'down',
      from: { kind: 'node', nodeId: 'a', side: 'bottom' },
      to: { kind: 'node', nodeId: 'c', side: 'top' },
    },
  ])
  expect(scene.threads).toEqual(board.threads)
  expect(scene.retiredNodeIds).toEqual([])
  expect(scene.retiredConnectorIds).toEqual([])
})

test('boardFromScene(sceneFromBoard(board)) round-trips the board exactly', () => {
  const board = sampleBoard()
  expect(boardFromScene(sceneFromBoard(board))).toEqual(board)
  const bare: Board = {
    id: 'board-2', title: 'Study', kind: 'study', revision: 1, items: [], links: [], threads: [],
  }
  expect(boardFromScene(sceneFromBoard(bare))).toEqual(bare)
})

test('conversion does not share mutable state with the source board', () => {
  const board = sampleBoard()
  const scene = sceneFromBoard(board)
  scene.nodes[0].title = 'Changed'
  scene.nodes[0].versions.x = 99
  scene.threads[0].comments[0].actor.role = 'admin'
  expect(board.items[0].title).toBe('Input validation')
  expect(board.items[0].versions.x).toBe(3)
  expect(board.threads[0].comments[0].actor.role).toBe('editor')
})

test('boardFromScene drops connectors with a free point endpoint', () => {
  const state = sampleState()
  const added = sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-point', label: 'free',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'point', x: 900, y: 900 },
    },
  })
  expect(added.scene.connectors.map(connector => connector.id)).toContain('link-point')
  expect(boardFromScene(added.scene).links.map(link => link.id)).toEqual(['link-1', 'link-2'])
})

test('add-node appends a live node on a known layer and rejects reused or layered-out ids', () => {
  const state = sampleState()
  const added = sceneReducer(state, { type: 'add-node', node: sceneNode('new-1', 'New card', 10, 20) })
  expect(nodeById(added.scene, 'new-1')).toEqual(sceneNode('new-1', 'New card', 10, 20))
  expect(added.past).toHaveLength(1)
  expect(sceneReducer(state, { type: 'add-node', node: sceneNode('a', 'Clash', 0, 0) })).toBe(state)
  expect(sceneReducer(state, { type: 'add-node', node: sceneNode('new-2', 'Nowhere', 0, 0, 'missing-layer') })).toBe(state)
})

test('move-nodes moves the group and bumps versions only for axes that changed', () => {
  const state = sampleState()
  const moved = sceneReducer(state, {
    type: 'move-nodes',
    moves: [
      { id: 'a', x: 90, y: 150 },
      { id: 'b', x: 440, y: 180 },
    ],
  })
  expect(nodeById(moved.scene, 'a')).toMatchObject({ x: 90, y: 150 })
  expect(nodeById(moved.scene, 'a')?.versions).toEqual({ ...fieldVersions, x: 4 })
  expect(nodeById(moved.scene, 'b')?.versions).toEqual({ ...fieldVersions, x: 4, y: 4 })
  expect(nodeById(moved.scene, 'c')?.versions).toEqual(fieldVersions)
  expect(sceneReducer(state, { type: 'move-nodes', moves: [{ id: 'a', x: 70, y: 150 }] })).toBe(state)
  expect(sceneReducer(state, {
    type: 'move-nodes',
    moves: [{ id: 'a', x: 0, y: 0 }, { id: 'missing', x: 0, y: 0 }],
  })).toBe(state)
})

test('resize-node clamps to the board minimums and bumps only changed size versions', () => {
  const state = sampleState()
  const resized = sceneReducer(state, { type: 'resize-node', id: 'a', width: 10, height: 300 })
  expect(nodeById(resized.scene, 'a')).toMatchObject({ width: 160, height: 300 })
  expect(nodeById(resized.scene, 'a')?.versions).toEqual({ ...fieldVersions, width: 4, height: 4 })
  const widened = sceneReducer(state, { type: 'resize-node', id: 'a', width: 400, height: 148 })
  expect(nodeById(widened.scene, 'a')?.versions).toEqual({ ...fieldVersions, width: 4 })
  expect(sceneReducer(state, { type: 'resize-node', id: 'a', width: 235, height: 148 })).toBe(state)
  expect(sceneReducer(state, { type: 'resize-node', id: 'missing', width: 400, height: 400 })).toBe(state)
})

test('remove-nodes cascades connectors, retires ids, and keeps threads anchored', () => {
  const state = sampleState()
  const withPoint = sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-point', label: '',
      from: { kind: 'node', nodeId: 'b', side: 'right' },
      to: { kind: 'point', x: 10, y: 10 },
    },
  })
  const removed = sceneReducer(withPoint, { type: 'remove-nodes', ids: ['b'] })
  expect(removed.scene.nodes.map(node => node.id)).toEqual(['a', 'c', 'frame-1'])
  expect(removed.scene.connectors.map(connector => connector.id)).toEqual(['link-2'])
  expect(removed.scene.retiredNodeIds).toEqual(['b'])
  expect(removed.scene.retiredConnectorIds).toEqual(['link-1', 'link-point'])
  expect(removed.scene.threads).toEqual(sampleBoard().threads)
  expect(sceneReducer(removed, { type: 'remove-nodes', ids: ['b'] })).toBe(removed)
  expect(sceneReducer(state, { type: 'remove-nodes', ids: ['a', 'missing'] })).toBe(state)
})

test('add-connector accepts node and point endpoints and rejects dangling or reused ids', () => {
  const state = sampleState()
  const added = sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-9', label: 'x',
      from: { kind: 'node', nodeId: 'b', side: 'bottom' },
      to: { kind: 'node', nodeId: 'c', side: 'top' },
    },
  })
  expect(added.scene.connectors.map(connector => connector.id)).toContain('link-9')
  const self = sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-self', label: '',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'a', side: 'left' },
    },
  })
  expect(self.scene.connectors.map(connector => connector.id)).toContain('link-self')
  expect(sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-10', label: '',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'missing', side: 'left' },
    },
  })).toBe(state)
  expect(sceneReducer(state, {
    type: 'add-connector',
    connector: {
      id: 'link-1', label: '',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'b', side: 'left' },
    },
  })).toBe(state)
})

test('remove-connector retires the connector id for good', () => {
  const state = sampleState()
  const removed = sceneReducer(state, { type: 'remove-connector', id: 'link-1' })
  expect(removed.scene.connectors.map(connector => connector.id)).toEqual(['link-2'])
  expect(removed.scene.retiredConnectorIds).toEqual(['link-1'])
  expect(sceneReducer(removed, { type: 'remove-connector', id: 'link-1' })).toBe(removed)
  expect(sceneReducer(removed, {
    type: 'add-connector',
    connector: {
      id: 'link-1', label: '',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'b', side: 'left' },
    },
  })).toBe(removed)
})

test('retired node ids stay retired after removal', () => {
  const state = sampleState()
  const removed = sceneReducer(state, { type: 'remove-nodes', ids: ['a'] })
  expect(sceneReducer(removed, { type: 'add-node', node: sceneNode('a', 'Back again', 0, 0) })).toBe(removed)
  expect(sceneReducer(removed, {
    type: 'duplicate-nodes',
    copies: [{ sourceId: 'b', id: 'a' }],
  })).toBe(removed)
})

test('duplicate-nodes mirrors the board copy titles, offset, and fields without copying links', () => {
  const board = sampleBoard()
  board.items.push(card('pre-copy', 'Input validation copy', 900, 150))
  const state = createSceneState(sceneFromBoard(board))
  const duplicated = sceneReducer(state, {
    type: 'duplicate-nodes',
    copies: [
      { sourceId: 'a', id: 'a-copy' },
      { sourceId: 'b', id: 'b-copy' },
    ],
  })
  const copyA = nodeById(duplicated.scene, 'a-copy')
  const copyB = nodeById(duplicated.scene, 'b-copy')
  expect(copyA).toMatchObject({
    kind: 'note', title: 'Input validation copy 2', x: 94, y: 174, width: 235, height: 148, ref: null,
  })
  expect(copyA?.text).toBe('Input validation text')
  expect(copyA?.versions).toEqual(fieldVersions)
  expect(copyB).toMatchObject({ title: 'Second card copy', x: 444, y: 174 })
  expect(duplicated.scene.connectors).toHaveLength(2)
  expect(duplicated.scene.threads).toHaveLength(2)
  expect(sceneReducer(state, {
    type: 'duplicate-nodes',
    copies: [{ sourceId: 'missing', id: 'x-copy' }],
  })).toBe(state)
  expect(sceneReducer(state, {
    type: 'duplicate-nodes',
    copies: [{ sourceId: 'a', id: 'dup' }, { sourceId: 'b', id: 'dup' }],
  })).toBe(state)
})

test('duplicate-nodes truncates long titles at 154 characters before the copy suffix', () => {
  const board = sampleBoard()
  board.items[0] = card('a', 'x'.repeat(200), 70, 150, 'note')
  const state = createSceneState(sceneFromBoard(board))
  const duplicated = sceneReducer(state, {
    type: 'duplicate-nodes',
    copies: [{ sourceId: 'a', id: 'long-copy' }],
  })
  expect(nodeById(duplicated.scene, 'long-copy')?.title).toBe(`${'x'.repeat(154)} copy`)
})

test('add-layer, reorder-layers, and move-nodes-to-layer keep layer order addressable', () => {
  const state = sampleState()
  const layered = sceneReducer(state, { type: 'add-layer', layer: { id: 'layer-2', name: 'Second' } })
  expect(layered.scene.layers.map(layer => layer.id)).toEqual([DEFAULT_LAYER_ID, 'layer-2'])
  expect(sceneReducer(layered, { type: 'add-layer', layer: { id: 'layer-2', name: 'Again' } })).toBe(layered)
  const reordered = sceneReducer(layered, { type: 'reorder-layers', layerIds: ['layer-2', DEFAULT_LAYER_ID] })
  expect(reordered.scene.layers.map(layer => layer.id)).toEqual(['layer-2', DEFAULT_LAYER_ID])
  expect(sceneReducer(layered, { type: 'reorder-layers', layerIds: [DEFAULT_LAYER_ID] })).toBe(layered)
  expect(sceneReducer(layered, { type: 'reorder-layers', layerIds: ['layer-2', 'layer-2'] })).toBe(layered)
  expect(sceneReducer(reordered, { type: 'reorder-layers', layerIds: ['layer-2', DEFAULT_LAYER_ID] })).toBe(reordered)
  const moved = sceneReducer(reordered, { type: 'move-nodes-to-layer', ids: ['a', 'b'], layerId: 'layer-2' })
  expect(nodeById(moved.scene, 'a')?.layerId).toBe('layer-2')
  expect(nodeById(moved.scene, 'b')?.layerId).toBe('layer-2')
  expect(nodeById(moved.scene, 'c')?.layerId).toBe(DEFAULT_LAYER_ID)
  expect(sceneReducer(moved, { type: 'move-nodes-to-layer', ids: ['a'], layerId: 'layer-2' })).toBe(moved)
  expect(sceneReducer(moved, { type: 'move-nodes-to-layer', ids: ['a'], layerId: 'missing' })).toBe(moved)
  expect(sceneReducer(moved, { type: 'move-nodes-to-layer', ids: ['a', 'missing'], layerId: DEFAULT_LAYER_ID })).toBe(moved)
})

test('undo and redo walk scene snapshots and a new edit clears the future stack', () => {
  const initial = sampleState()
  const added = sceneReducer(initial, { type: 'add-node', node: sceneNode('new-1', 'New card', 10, 20) })
  const moved = sceneReducer(added, { type: 'move-nodes', moves: [{ id: 'new-1', x: 30, y: 40 }] })
  const undone = sceneReducer(moved, { type: 'undo' })
  expect(undone.scene).toBe(added.scene)
  const undoneTwice = sceneReducer(undone, { type: 'undo' })
  expect(undoneTwice.scene).toBe(initial.scene)
  expect(sceneReducer(undoneTwice, { type: 'undo' })).toBe(undoneTwice)
  const redone = sceneReducer(undone, { type: 'redo' })
  expect(redone.scene).toBe(moved.scene)
  expect(sceneReducer(redone, { type: 'redo' })).toBe(redone)
  const branched = sceneReducer(undone, { type: 'add-node', node: sceneNode('other', 'Branch', 0, 0) })
  expect(branched.future).toEqual([])
  expect(sceneReducer(branched, { type: 'redo' })).toBe(branched)
})

test('undo restores removed nodes and their retired sets', () => {
  const state = sampleState()
  const removed = sceneReducer(state, { type: 'remove-nodes', ids: ['b'] })
  const restored = sceneReducer(removed, { type: 'undo' })
  expect(restored.scene).toBe(state.scene)
  expect(restored.scene.retiredNodeIds).toEqual([])
})

test('illegal actions leave state and history untouched', () => {
  const state = sampleState()
  const edited = sceneReducer(state, { type: 'move-nodes', moves: [{ id: 'a', x: 1, y: 2 }] })
  expect(edited.past).toHaveLength(1)
  const rejected = sceneReducer(edited, { type: 'remove-nodes', ids: ['missing'] })
  expect(rejected).toBe(edited)
  expect(rejected.past).toHaveLength(1)
  expect(rejected.future).toEqual([])
})

test('the scene invariant holds after an arbitrary deterministic action sequence', () => {
  let seed = 42
  const rand = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648
    return seed / 2147483648
  }
  const pick = <T,>(items: T[]): T | undefined => items[Math.floor(rand() * items.length)]
  let state = sampleState()
  const initialScene = state.scene
  const initialCopy = structuredClone(initialScene)
  let counter = 0
  for (let step = 0; step < 200; step++) {
    const scene = state.scene
    const previousRetiredNodes = [...scene.retiredNodeIds]
    const previousRetiredConnectors = [...scene.retiredConnectorIds]
    const choice = Math.floor(rand() * 10)
    let action: SceneAction
    if (choice === 0 || !scene.nodes.length) {
      action = {
        type: 'add-node',
        node: sceneNode(`gen-${counter++}`, 'Generated', Math.floor(rand() * 800), Math.floor(rand() * 800)),
      }
    } else if (choice === 1) {
      const target = pick(scene.nodes)
      action = {
        type: 'move-nodes',
        moves: [{ id: target?.id ?? 'missing', x: Math.floor(rand() * 800), y: Math.floor(rand() * 800) }],
      }
    } else if (choice === 2) {
      const target = pick(scene.nodes)
      action = {
        type: 'resize-node', id: target?.id ?? 'missing',
        width: Math.floor(rand() * 500), height: Math.floor(rand() * 500),
      }
    } else if (choice === 3) {
      const target = pick(scene.nodes)
      action = { type: 'remove-nodes', ids: [target?.id ?? 'missing'] }
    } else if (choice === 4) {
      const source = pick(scene.nodes)
      const target = rand() < 0.3
        ? { kind: 'point' as const, x: Math.floor(rand() * 800), y: Math.floor(rand() * 800) }
        : { kind: 'node' as const, nodeId: pick(scene.nodes)?.id ?? 'missing', side: 'left' as const }
      action = {
        type: 'add-connector',
        connector: {
          id: `gen-link-${counter++}`, label: '',
          from: { kind: 'node', nodeId: source?.id ?? 'missing', side: 'right' },
          to: target,
        },
      }
    } else if (choice === 5) {
      action = { type: 'remove-connector', id: pick(scene.connectors)?.id ?? 'missing' }
    } else if (choice === 6) {
      const source = pick(scene.nodes)
      action = {
        type: 'duplicate-nodes',
        copies: [{ sourceId: source?.id ?? 'missing', id: `gen-copy-${counter++}` }],
      }
    } else if (choice === 7) {
      action = { type: 'add-layer', layer: { id: `gen-layer-${counter++}`, name: 'Generated layer' } }
    } else if (choice === 8) {
      const target = pick(scene.nodes)
      const layer = pick(scene.layers)
      action = {
        type: 'move-nodes-to-layer',
        ids: [target?.id ?? 'missing'], layerId: layer?.id ?? 'missing',
      }
    } else {
      action = { type: 'reorder-layers', layerIds: scene.layers.map(layer => layer.id).reverse() }
    }
    state = sceneReducer(state, action)
    assertInvariant(state.scene)
    for (const id of previousRetiredNodes) expect(state.scene.retiredNodeIds).toContain(id)
    for (const id of previousRetiredConnectors) expect(state.scene.retiredConnectorIds).toContain(id)
  }
  expect(initialScene).toEqual(initialCopy)
})
