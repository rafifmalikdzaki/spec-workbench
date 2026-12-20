import { SpatialGrid, type Point, type Rect } from '../boardEngine'
import type { Camera } from '../workspace'
import { anchorPoint, routeSceneConnector, ANCHOR_SIDES } from './render'
import type { AnchorSide, Scene, SceneNode } from './scene'

export type PortHit = { type: 'port'; nodeId: string; side: AnchorSide }
export type HitResult =
  | PortHit
  | { type: 'node'; nodeId: string }
  | { type: 'connector'; connectorId: string }
  | { type: 'frame'; nodeId: string }
  | { type: 'canvas' }

function worldPoint(camera: Camera, screenPoint: Point): Point {
  const scale = camera.scale > 0 ? camera.scale : 1
  return { x: (screenPoint.x - camera.x) / scale, y: (screenPoint.y - camera.y) / scale }
}

function worldTolerance(camera: Camera, tolerancePx: number): number {
  const scale = camera.scale > 0 ? camera.scale : 1
  return tolerancePx / scale
}

function inside(point: Point, rect: Rect): boolean {
  return point.x >= rect.x && point.x <= rect.x + rect.width && point.y >= rect.y && point.y <= rect.y + rect.height
}

function distanceToSegment(point: Point, start: Point, end: Point): number {
  const dx = end.x - start.x
  const dy = end.y - start.y
  const lengthSquared = dx * dx + dy * dy
  if (lengthSquared <= 0) return Math.hypot(point.x - start.x, point.y - start.y)
  const t = Math.max(0, Math.min(1, ((point.x - start.x) * dx + (point.y - start.y) * dy) / lengthSquared))
  return Math.hypot(point.x - (start.x + dx * t), point.y - (start.y + dy * t))
}

function distanceToPolyline(point: Point, points: Point[]): number {
  if (points.length === 0) return Infinity
  if (points.length === 1) return Math.hypot(point.x - points[0].x, point.y - points[0].y)
  let best = Infinity
  for (let index = 1; index < points.length; index++) {
    best = Math.min(best, distanceToSegment(point, points[index - 1], points[index]))
  }
  return best
}

export function portAt(
  scene: Scene, camera: Camera, screenPoint: Point, tolerancePx = 6,
): { nodeId: string; side: AnchorSide } | null {
  const world = worldPoint(camera, screenPoint)
  const tolerance = worldTolerance(camera, tolerancePx)
  let best: { nodeId: string; side: AnchorSide; distance: number } | null = null
  for (const node of scene.nodes) {
    if (node.kind === 'frame') continue
    for (const side of ANCHOR_SIDES) {
      const port = anchorPoint(node, side)
      const distance = Math.hypot(world.x - port.x, world.y - port.y)
      if (distance <= tolerance && (!best || distance < best.distance)) {
        best = { nodeId: node.id, side, distance }
      }
    }
  }
  return best ? { nodeId: best.nodeId, side: best.side } : null
}

export function hitTest(
  scene: Scene, camera: Camera, screenPoint: Point, tolerancePx = 6,
): HitResult {
  const port = portAt(scene, camera, screenPoint, tolerancePx)
  if (port) return { type: 'port', nodeId: port.nodeId, side: port.side }

  const world = worldPoint(camera, screenPoint)

  for (let index = scene.nodes.length - 1; index >= 0; index--) {
    const node = scene.nodes[index]
    if (node.kind !== 'frame' && inside(world, node)) return { type: 'node', nodeId: node.id }
  }

  const tolerance = worldTolerance(camera, tolerancePx)
  const nodesById = new Map(scene.nodes.map(node => [node.id, node]))
  let connectorHit: string | null = null
  let connectorDistance = Infinity
  for (const connector of scene.connectors) {
    const routed = routeSceneConnector(connector, nodesById)
    if (!routed) continue
    const distance = distanceToPolyline(world, routed.points)
    if (distance <= tolerance && distance < connectorDistance) {
      connectorDistance = distance
      connectorHit = connector.id
    }
  }
  if (connectorHit) return { type: 'connector', connectorId: connectorHit }

  for (let index = scene.nodes.length - 1; index >= 0; index--) {
    const node = scene.nodes[index]
    if (node.kind === 'frame' && inside(world, node)) return { type: 'frame', nodeId: node.id }
  }

  return { type: 'canvas' }
}

export function nodesInRect(
  scene: Scene, worldRect: Rect, options: { includeFrames?: boolean } = {},
): SceneNode[] {
  if (worldRect.width <= 0 || worldRect.height <= 0) return []
  const found = new SpatialGrid(scene.nodes).query(worldRect)
  return found.filter(node => options.includeFrames || node.kind !== 'frame')
}
