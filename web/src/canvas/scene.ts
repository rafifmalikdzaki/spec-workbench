import type { Board, BoardSummary, Card, CardFields, ItemKind, Thread } from '../workspace'

export type NodeKind = ItemKind

export type AnchorSide = 'top' | 'right' | 'bottom' | 'left'

export type NodeEndpoint = { kind: 'node'; nodeId: string; side: AnchorSide }
export type PointEndpoint = { kind: 'point'; x: number; y: number }
export type ConnectorEndpoint = NodeEndpoint | PointEndpoint

export type SceneLayer = { id: string; name: string }

export type SceneNode = CardFields & {
  id: string
  kind: NodeKind
  layerId: string
  versions: Record<keyof CardFields, number>
}

export type SceneConnector = {
  id: string
  from: ConnectorEndpoint
  to: ConnectorEndpoint
  label: string
}

export type SceneThread = Thread

export type Scene = {
  board: BoardSummary
  layers: SceneLayer[]
  nodes: SceneNode[]
  connectors: SceneConnector[]
  threads: SceneThread[]
  retiredNodeIds: string[]
  retiredConnectorIds: string[]
}

export const DEFAULT_LAYER_ID = 'default'

function facingSides(from: Card, to: Card): readonly [AnchorSide, AnchorSide] {
  const dx = to.x + to.width / 2 - (from.x + from.width / 2)
  const dy = to.y + to.height / 2 - (from.y + from.height / 2)
  const horizontalGap = Math.abs(dx) - (from.width + to.width) / 2
  const verticalGap = Math.abs(dy) - (from.height + to.height) / 2
  if (horizontalGap >= verticalGap) return dx >= 0 ? ['right', 'left'] : ['left', 'right']
  return dy >= 0 ? ['bottom', 'top'] : ['top', 'bottom']
}

function cloneThread(thread: SceneThread): SceneThread {
  return {
    ...thread,
    comments: thread.comments.map(comment => ({ ...comment, actor: { ...comment.actor } })),
  }
}

export function sceneFromBoard(board: Board): Scene {
  const { items, links, threads, ...summary } = board
  const byId = new Map(items.map(item => [item.id, item]))
  return {
    board: structuredClone(summary),
    layers: [{ id: DEFAULT_LAYER_ID, name: 'Default' }],
    nodes: items.map(item => ({
      ...item,
      layerId: DEFAULT_LAYER_ID,
      versions: { ...item.versions },
    })),
    connectors: links.map(link => {
      const source = byId.get(link.from)
      const target = byId.get(link.to)
      const [fromSide, toSide] = source && target ? facingSides(source, target) : (['right', 'left'] as const)
      return {
        id: link.id,
        from: { kind: 'node' as const, nodeId: link.from, side: fromSide },
        to: { kind: 'node' as const, nodeId: link.to, side: toSide },
        label: link.label,
      }
    }),
    threads: threads.map(cloneThread),
    retiredNodeIds: [],
    retiredConnectorIds: [],
  }
}

export function boardFromScene(scene: Scene): Board {
  return {
    ...structuredClone(scene.board),
    items: scene.nodes.map(({ layerId, ...card }) => ({ ...card, versions: { ...card.versions } })),
    links: scene.connectors.flatMap(connector => {
      if (connector.from.kind !== 'node' || connector.to.kind !== 'node') return []
      return [{
        id: connector.id,
        from: connector.from.nodeId,
        to: connector.to.nodeId,
        label: connector.label,
      }]
    }),
    threads: scene.threads.map(cloneThread),
  }
}
