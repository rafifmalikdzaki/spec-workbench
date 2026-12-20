import { MIN_ITEM_HEIGHT, MIN_ITEM_WIDTH } from '../boardEngine'
import type { ConnectorEndpoint, Scene, SceneConnector, SceneLayer, SceneNode } from './scene'

export type SceneState = { scene: Scene; past: Scene[]; future: Scene[] }

export type SceneAction =
  | { type: 'add-layer'; layer: SceneLayer }
  | { type: 'add-node'; node: SceneNode }
  | { type: 'move-nodes'; moves: { id: string; x: number; y: number }[] }
  | { type: 'resize-node'; id: string; width: number; height: number }
  | { type: 'remove-nodes'; ids: string[] }
  | { type: 'add-connector'; connector: SceneConnector }
  | { type: 'remove-connector'; id: string }
  | { type: 'duplicate-nodes'; copies: { sourceId: string; id: string }[] }
  | { type: 'reorder-layers'; layerIds: string[] }
  | { type: 'move-nodes-to-layer'; ids: string[]; layerId: string }
  | { type: 'undo' }
  | { type: 'redo' }

export function createSceneState(scene: Scene): SceneState {
  return { scene, past: [], future: [] }
}

function cloneNode(node: SceneNode): SceneNode {
  return { ...node, versions: { ...node.versions } }
}

function cloneConnector(connector: SceneConnector): SceneConnector {
  return { ...connector, from: { ...connector.from }, to: { ...connector.to } }
}

function endpointLive(endpoint: ConnectorEndpoint, nodeIds: Set<string>): boolean {
  if (endpoint.kind === 'point') return Number.isFinite(endpoint.x) && Number.isFinite(endpoint.y)
  return nodeIds.has(endpoint.nodeId)
}

function touchesAny(endpoint: ConnectorEndpoint, nodeIds: Set<string>): boolean {
  return endpoint.kind === 'node' && nodeIds.has(endpoint.nodeId)
}

function addLayer(scene: Scene, layer: SceneLayer): Scene | null {
  if (!layer.id || scene.layers.some(candidate => candidate.id === layer.id)) return null
  return { ...scene, layers: [...scene.layers, { ...layer }] }
}

function addNode(scene: Scene, node: SceneNode): Scene | null {
  if (!node.id) return null
  if (scene.nodes.some(candidate => candidate.id === node.id)) return null
  if (scene.retiredNodeIds.includes(node.id)) return null
  if (!scene.layers.some(layer => layer.id === node.layerId)) return null
  if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) return null
  if (!Number.isFinite(node.width) || !Number.isFinite(node.height)) return null
  if (node.width <= 0 || node.height <= 0) return null
  return { ...scene, nodes: [...scene.nodes, cloneNode(node)] }
}

function moveNodes(scene: Scene, moves: { id: string; x: number; y: number }[]): Scene | null {
  if (!moves.length) return null
  const live = new Set(scene.nodes.map(node => node.id))
  if (moves.some(move => !live.has(move.id))) return null
  if (moves.some(move => !Number.isFinite(move.x) || !Number.isFinite(move.y))) return null
  const byId = new Map(moves.map(move => [move.id, move]))
  let changed = false
  const nodes = scene.nodes.map(node => {
    const move = byId.get(node.id)
    if (!move || (move.x === node.x && move.y === node.y)) return node
    changed = true
    return {
      ...node,
      x: move.x,
      y: move.y,
      versions: {
        ...node.versions,
        ...(move.x !== node.x ? { x: node.versions.x + 1 } : {}),
        ...(move.y !== node.y ? { y: node.versions.y + 1 } : {}),
      },
    }
  })
  return changed ? { ...scene, nodes } : null
}

function resizeNode(scene: Scene, id: string, width: number, height: number): Scene | null {
  if (!Number.isFinite(width) || !Number.isFinite(height)) return null
  const nextWidth = Math.max(MIN_ITEM_WIDTH, Math.round(width))
  const nextHeight = Math.max(MIN_ITEM_HEIGHT, Math.round(height))
  let changed = false
  const nodes = scene.nodes.map(node => {
    if (node.id !== id) return node
    if (nextWidth === node.width && nextHeight === node.height) return node
    changed = true
    return {
      ...node,
      width: nextWidth,
      height: nextHeight,
      versions: {
        ...node.versions,
        ...(nextWidth !== node.width ? { width: node.versions.width + 1 } : {}),
        ...(nextHeight !== node.height ? { height: node.versions.height + 1 } : {}),
      },
    }
  })
  return changed ? { ...scene, nodes } : null
}

function removeNodes(scene: Scene, ids: string[]): Scene | null {
  const removed = [...new Set(ids)]
  if (!removed.length) return null
  const removedSet = new Set(removed)
  if (removed.some(id => !scene.nodes.some(node => node.id === id))) return null
  const cascaded = scene.connectors
    .filter(connector => touchesAny(connector.from, removedSet) || touchesAny(connector.to, removedSet))
    .map(connector => connector.id)
  return {
    ...scene,
    nodes: scene.nodes.filter(node => !removedSet.has(node.id)),
    connectors: scene.connectors.filter(
      connector => !touchesAny(connector.from, removedSet) && !touchesAny(connector.to, removedSet),
    ),
    retiredNodeIds: [...scene.retiredNodeIds, ...removed],
    retiredConnectorIds: [...scene.retiredConnectorIds, ...cascaded],
  }
}

function addConnector(scene: Scene, connector: SceneConnector): Scene | null {
  if (!connector.id) return null
  if (scene.connectors.some(candidate => candidate.id === connector.id)) return null
  if (scene.retiredConnectorIds.includes(connector.id)) return null
  const nodeIds = new Set(scene.nodes.map(node => node.id))
  if (!endpointLive(connector.from, nodeIds) || !endpointLive(connector.to, nodeIds)) return null
  return { ...scene, connectors: [...scene.connectors, cloneConnector(connector)] }
}

function removeConnector(scene: Scene, id: string): Scene | null {
  if (!scene.connectors.some(connector => connector.id === id)) return null
  return {
    ...scene,
    connectors: scene.connectors.filter(connector => connector.id !== id),
    retiredConnectorIds: [...scene.retiredConnectorIds, id],
  }
}

function duplicateNodes(scene: Scene, copies: { sourceId: string; id: string }[]): Scene | null {
  if (!copies.length) return null
  const live = new Set(scene.nodes.map(node => node.id))
  const fresh = new Set(copies.map(copy => copy.id))
  if (fresh.size !== copies.length) return null
  if (copies.some(copy => !copy.id || live.has(copy.id) || scene.retiredNodeIds.includes(copy.id))) return null
  const byId = new Map(scene.nodes.map(node => [node.id, node]))
  const taken = new Set(scene.nodes.map(node => node.title))
  const created: SceneNode[] = []
  for (const copy of copies) {
    const source = byId.get(copy.sourceId)
    if (!source) return null
    const base = `${source.title.slice(0, 154)} copy`
    let title = base
    for (let index = 2; taken.has(title); index++) title = `${base} ${index}`
    taken.add(title)
    created.push({
      ...source,
      id: copy.id,
      title,
      x: source.x + 24,
      y: source.y + 24,
      versions: { ...source.versions },
    })
  }
  return { ...scene, nodes: [...scene.nodes, ...created] }
}

function reorderLayers(scene: Scene, layerIds: string[]): Scene | null {
  if (layerIds.length !== scene.layers.length) return null
  if (new Set(layerIds).size !== layerIds.length) return null
  const byId = new Map(scene.layers.map(layer => [layer.id, layer]))
  const layers = layerIds.flatMap(id => {
    const layer = byId.get(id)
    return layer ? [layer] : []
  })
  if (layers.length !== scene.layers.length) return null
  if (layers.every((layer, index) => layer.id === scene.layers[index]?.id)) return null
  return { ...scene, layers }
}

function moveNodesToLayer(scene: Scene, ids: string[], layerId: string): Scene | null {
  const unique = [...new Set(ids)]
  if (!unique.length) return null
  if (!scene.layers.some(layer => layer.id === layerId)) return null
  const wanted = new Set(unique)
  if (unique.some(id => !scene.nodes.some(node => node.id === id))) return null
  let changed = false
  const nodes = scene.nodes.map(node => {
    if (!wanted.has(node.id) || node.layerId === layerId) return node
    changed = true
    return { ...node, layerId }
  })
  return changed ? { ...scene, nodes } : null
}

function applySceneAction(scene: Scene, action: SceneAction): Scene | null {
  switch (action.type) {
    case 'add-layer': return addLayer(scene, action.layer)
    case 'add-node': return addNode(scene, action.node)
    case 'move-nodes': return moveNodes(scene, action.moves)
    case 'resize-node': return resizeNode(scene, action.id, action.width, action.height)
    case 'remove-nodes': return removeNodes(scene, action.ids)
    case 'add-connector': return addConnector(scene, action.connector)
    case 'remove-connector': return removeConnector(scene, action.id)
    case 'duplicate-nodes': return duplicateNodes(scene, action.copies)
    case 'reorder-layers': return reorderLayers(scene, action.layerIds)
    case 'move-nodes-to-layer': return moveNodesToLayer(scene, action.ids, action.layerId)
    case 'undo':
    case 'redo':
      return null
    default: {
      const exhaustive: never = action
      void exhaustive
      return null
    }
  }
}

export function sceneReducer(state: SceneState, action: SceneAction): SceneState {
  if (action.type === 'undo') {
    const previous = state.past[state.past.length - 1]
    if (!previous) return state
    return { scene: previous, past: state.past.slice(0, -1), future: [state.scene, ...state.future] }
  }
  if (action.type === 'redo') {
    const next = state.future[0]
    if (!next) return state
    return { scene: next, past: [...state.past, state.scene], future: state.future.slice(1) }
  }
  const next = applySceneAction(state.scene, action)
  if (!next) return state
  return { scene: next, past: [...state.past, state.scene], future: [] }
}
