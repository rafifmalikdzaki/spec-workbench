import type { Camera, Card, CardFields } from './workspace'

export type Point = { x: number; y: number }
export type Size = { width: number; height: number }
export type Rect = { x: number; y: number; width: number; height: number }
export type Bounds = { minX: number; minY: number; maxX: number; maxY: number }
export type Box = Pick<CardFields, 'x' | 'y' | 'width' | 'height'>
export type GeometryItem = Box & { id: string; kind?: Card['kind'] }

export const MIN_SCALE = .25
export const MAX_SCALE = 2.5
export const GRID_STEP = 8
export const DOT_STEP = 24
export const MIN_ITEM_WIDTH = 160
export const MIN_ITEM_HEIGHT = 104

export const clampScale = (scale: number) => Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale))

export function zoomAround(camera: Camera, scale: number, x: number, y: number): Camera {
  const nextScale = clampScale(scale)
  const ratio = nextScale / camera.scale
  return { x: x - (x - camera.x) * ratio, y: y - (y - camera.y) * ratio, scale: nextScale }
}

export function panBy(camera: Camera, dx: number, dy: number): Camera {
  return { ...camera, x: camera.x + dx, y: camera.y + dy }
}

export function screenToWorld(camera: Camera, x: number, y: number): Point {
  return { x: (x - camera.x) / camera.scale, y: (y - camera.y) / camera.scale }
}

export function worldToScreen(camera: Camera, x: number, y: number): Point {
  return { x: x * camera.scale + camera.x, y: y * camera.scale + camera.y }
}

export function viewportWorldRect(camera: Camera, width: number, height: number, margin = 0): Rect {
  const topLeft = screenToWorld(camera, -margin, -margin)
  const bottomRight = screenToWorld(camera, width + margin, height + margin)
  return {
    x: topLeft.x,
    y: topLeft.y,
    width: bottomRight.x - topLeft.x,
    height: bottomRight.y - topLeft.y,
  }
}

export function itemRect(item: Box): Rect {
  return { x: item.x, y: item.y, width: item.width, height: item.height }
}

export function intersects(a: Rect, b: Rect) {
  return a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y
}

export function itemBounds(items: Box[]): Bounds | null {
  if (!items.length) return null
  return {
    minX: Math.min(...items.map(item => item.x)),
    minY: Math.min(...items.map(item => item.y)),
    maxX: Math.max(...items.map(item => item.x + item.width)),
    maxY: Math.max(...items.map(item => item.y + item.height)),
  }
}

export type FitInsets = { top?: number; bottom?: number; left?: number; right?: number }
const DEFAULT_FIT_INSETS: Required<FitInsets> = { top: 30, bottom: 84, left: 48, right: 48 }

function resolveInsets(insets: FitInsets = {}) {
  return { ...DEFAULT_FIT_INSETS, ...insets }
}

export function fitCamera(size: Size, items: Box[], insets: FitInsets = {}): Camera {
  const bounds = itemBounds(items)
  if (!bounds) return { x: 0, y: 0, scale: 1 }
  const { top, bottom, left, right } = resolveInsets(insets)
  const usableWidth = Math.max(1, size.width - left - right)
  const usableHeight = Math.max(1, size.height - top - bottom)
  const spanX = Math.max(1, bounds.maxX - bounds.minX)
  const spanY = Math.max(1, bounds.maxY - bounds.minY)
  // A phone needs cards at reading size more than it needs the whole board, so
  // the floor is higher there and the reader pans the rest.
  const floor = size.width < 600 ? .45 : MIN_SCALE
  const scale = Math.max(floor, Math.min(1.5, usableWidth / spanX, usableHeight / spanY))
  return {
    scale,
    x: left + (usableWidth - scale * spanX) / 2 - bounds.minX * scale,
    y: top + (usableHeight - scale * spanY) / 2 - bounds.minY * scale,
  }
}

export function contentFits(size: Size, items: Box[], insets: FitInsets = {}) {
  const bounds = itemBounds(items)
  if (!bounds) return true
  const { top, bottom, left, right } = resolveInsets(insets)
  return bounds.minX >= left && bounds.minY >= top &&
    bounds.maxX <= size.width - right && bounds.maxY <= size.height - bottom
}

export function itemPosition(items: Box[], x: number, y: number, width: number, height: number) {
  const gap = 24
  const objects = items.filter(item => ('kind' in item ? item.kind !== 'frame' : true))
  const candidates = [{ x, y }, ...objects.flatMap(item => [
    { x: item.x - width - gap, y }, { x: item.x + item.width + gap, y },
    { x, y: item.y - height - gap }, { x, y: item.y + item.height + gap },
  ])]
  return candidates.filter(point => objects.every(item => (
    point.x + width + gap <= item.x || item.x + item.width + gap <= point.x ||
    point.y + height + gap <= item.y || item.y + item.height + gap <= point.y
  ))).sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0] ?? { x, y }
}

export const snapValue = (value: number, step = GRID_STEP) => Math.round(value / step) * step

export function snapMoveDelta(lead: Box, dx: number, dy: number, snap: boolean) {
  if (!snap) return { dx: Math.round(lead.x + dx) - lead.x, dy: Math.round(lead.y + dy) - lead.y }
  return { dx: snapValue(lead.x + dx) - lead.x, dy: snapValue(lead.y + dy) - lead.y }
}

export function resizePatch(item: Box, dx: number, dy: number, snap: boolean) {
  const rawWidth = Math.max(MIN_ITEM_WIDTH, Math.round(item.width + dx))
  const rawHeight = Math.max(MIN_ITEM_HEIGHT, Math.round(item.height + dy))
  return {
    width: snap ? snapValue(rawWidth) : rawWidth,
    height: snap ? snapValue(rawHeight) : rawHeight,
  }
}

export function marqueeRect(start: Point, current: Point): Rect {
  return {
    x: Math.min(start.x, current.x),
    y: Math.min(start.y, current.y),
    width: Math.abs(current.x - start.x),
    height: Math.abs(current.y - start.y),
  }
}

/**
 * Uniform grid index for viewport queries and marquee selection. It keeps the
 * spatial part of the canvas O(neighbourhood) instead of scanning every card
 * for each pointer gesture, and leaves the item list untouched.
 */
export class SpatialGrid<T extends GeometryItem> {
  private readonly cells = new Map<string, T[]>()
  private readonly order = new Map<string, number>()
  private readonly cellSize: number

  constructor(private readonly items: T[], cellSize = 512) {
    this.cellSize = Math.max(64, cellSize)
    items.forEach((item, index) => {
      this.order.set(item.id, index)
      for (const key of this.keysFor(item.x, item.y, item.x + item.width, item.y + item.height)) {
        const bucket = this.cells.get(key)
        if (bucket) bucket.push(item)
        else this.cells.set(key, [item])
      }
    })
  }

  private keysFor(minX: number, minY: number, maxX: number, maxY: number) {
    const cell = this.cellSize
    const left = Math.floor(minX / cell)
    const right = Math.floor((maxX - Number.EPSILON) / cell)
    const top = Math.floor(minY / cell)
    const bottom = Math.floor((maxY - Number.EPSILON) / cell)
    const keys: string[] = []
    for (let column = left; column <= right; column++) {
      for (let row = top; row <= bottom; row++) keys.push(`${column}:${row}`)
    }
    return keys
  }

  query(rect: Rect): T[] {
    if (rect.width <= 0 || rect.height <= 0) return []
    const hits = new Map<string, T>()
    for (const key of this.keysFor(rect.x, rect.y, rect.x + rect.width, rect.y + rect.height)) {
      for (const item of this.cells.get(key) ?? []) {
        if (!hits.has(item.id) && intersects(itemRect(item), rect)) hits.set(item.id, item)
      }
    }
    return [...hits.values()].sort((a, b) => (this.order.get(a.id) ?? 0) - (this.order.get(b.id) ?? 0))
  }

  all() { return this.items }
}

export function selectInMarquee<T extends GeometryItem>(
  items: T[], rect: Rect, includeFrames = false, index?: SpatialGrid<T>,
) {
  if (rect.width <= 0 || rect.height <= 0) return []
  const found = index ? index.query(rect) : new SpatialGrid(items).query(rect)
  return found.filter(item => includeFrames || item.kind !== 'frame').map(item => item.id)
}

export function visibleItems<T extends GeometryItem>(items: T[], camera: Camera, size: Size, margin = 320) {
  const rect = viewportWorldRect(camera, size.width, size.height, margin)
  return new SpatialGrid(items).query(rect)
}

export type LinkPath = { path: string; label: Point; source: Point; target: Point }

export function routeLink(from: Box, to: Box): LinkPath {
  const fromCenter = { x: from.x + from.width / 2, y: from.y + from.height / 2 }
  const toCenter = { x: to.x + to.width / 2, y: to.y + to.height / 2 }
  const dx = toCenter.x - fromCenter.x
  const dy = toCenter.y - fromCenter.y
  const horizontalGap = Math.abs(dx) - (from.width + to.width) / 2
  const verticalGap = Math.abs(dy) - (from.height + to.height) / 2
  const horizontal = horizontalGap >= verticalGap
  let x1: number; let y1: number; let x2: number; let y2: number
  let c1x: number; let c1y: number; let c2x: number; let c2y: number
  if (horizontal) {
    const direction = dx >= 0 ? 1 : -1
    x1 = direction > 0 ? from.x + from.width : from.x
    y1 = fromCenter.y
    x2 = direction > 0 ? to.x : to.x + to.width
    y2 = toCenter.y
    const reach = Math.max(36, Math.min(170, Math.abs(x2 - x1) * .42 + Math.abs(dy) * .08))
    c1x = x1 + direction * reach; c1y = y1
    c2x = x2 - direction * reach; c2y = y2
  } else {
    const direction = dy >= 0 ? 1 : -1
    x1 = fromCenter.x
    y1 = direction > 0 ? from.y + from.height : from.y
    x2 = toCenter.x
    y2 = direction > 0 ? to.y : to.y + to.height
    const reach = Math.max(36, Math.min(170, Math.abs(y2 - y1) * .42 + Math.abs(dx) * .08))
    c1x = x1; c1y = y1 + direction * reach
    c2x = x2; c2y = y2 - direction * reach
  }
  return {
    path: `M${round(x1)},${round(y1)} C${round(c1x)},${round(c1y)} ${round(c2x)},${round(c2y)} ${round(x2)},${round(y2)}`,
    label: {
      x: round((x1 + 3 * c1x + 3 * c2x + x2) / 8),
      y: round((y1 + 3 * c1y + 3 * c2y + y2) / 8 - 10),
    },
    source: { x: round(x1), y: round(y1) },
    target: { x: round(x2), y: round(y2) },
  }
}

export function routeToPoint(from: Box, point: Point): string {
  const center = { x: from.x + from.width / 2, y: from.y + from.height / 2 }
  const dx = point.x - center.x
  const dy = point.y - center.y
  const horizontal = Math.abs(dx) > Math.abs(dy) * .75
  if (horizontal) {
    const direction = dx >= 0 ? 1 : -1
    const x1 = direction > 0 ? from.x + from.width : from.x
    const y1 = center.y
    const reach = Math.max(28, Math.min(120, Math.abs(dx) * .5))
    return `M${round(x1)},${round(y1)} C${round(x1 + direction * reach)},${round(y1)} ${round(point.x - direction * reach * .5)},${round(point.y)} ${round(point.x)},${round(point.y)}`
  }
  const direction = dy >= 0 ? 1 : -1
  const x1 = center.x
  const y1 = direction > 0 ? from.y + from.height : from.y
  const reach = Math.max(28, Math.min(120, Math.abs(dy) * .5))
  return `M${round(x1)},${round(y1)} C${round(x1)},${round(y1 + direction * reach)} ${round(point.x)},${round(point.y - direction * reach * .5)} ${round(point.x)},${round(point.y)}`
}

const round = (value: number) => Math.round(value * 100) / 100

export type MinimapProjection = {
  minX: number; minY: number; maxX: number; maxY: number
  scale: number; offsetX: number; offsetY: number
  width: number; height: number
}

export function minimapProjection(
  items: Box[], viewport: Rect | null, width: number, height: number, padding = 8,
): MinimapProjection | null {
  const bounds = itemBounds(items)
  const minX = Math.min(bounds?.minX ?? Infinity, viewport?.x ?? Infinity)
  const minY = Math.min(bounds?.minY ?? Infinity, viewport?.y ?? Infinity)
  const maxX = Math.max(bounds?.maxX ?? -Infinity, viewport ? viewport.x + viewport.width : -Infinity)
  const maxY = Math.max(bounds?.maxY ?? -Infinity, viewport ? viewport.y + viewport.height : -Infinity)
  if (!Number.isFinite(minX) || !Number.isFinite(minY) || !Number.isFinite(maxX) || !Number.isFinite(maxY)) return null
  const margin = 90
  const left = minX - margin; const top = minY - margin
  const spanX = Math.max(1, maxX - minX + margin * 2)
  const spanY = Math.max(1, maxY - minY + margin * 2)
  const scale = Math.min((width - padding * 2) / spanX, (height - padding * 2) / spanY)
  return {
    minX: left, minY: top, maxX: minX + spanX, maxY: minY + spanY,
    scale,
    offsetX: padding + (width - padding * 2 - spanX * scale) / 2 - left * scale,
    offsetY: padding + (height - padding * 2 - spanY * scale) / 2 - top * scale,
    width, height,
  }
}

export function projectMinimap(projection: MinimapProjection, x: number, y: number): Point {
  return { x: projection.offsetX + x * projection.scale, y: projection.offsetY + y * projection.scale }
}

export function unprojectMinimap(projection: MinimapProjection, x: number, y: number): Point {
  return { x: (x - projection.offsetX) / projection.scale, y: (y - projection.offsetY) / projection.scale }
}
