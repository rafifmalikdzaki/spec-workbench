import { useRef, type PointerEvent } from 'react'
import type { Camera, Card, Link } from './workspace'
import {
  minimapProjection, projectMinimap, unprojectMinimap, viewportWorldRect, type Point,
} from './boardEngine'

const WIDTH = 164
const HEIGHT = 108
const PADDING = 7

export function BoardMinimap({ items, links, camera, viewport, selectedIds, onNavigate }: {
  items: Card[]
  links: Link[]
  camera: Camera
  viewport: { width: number; height: number }
  selectedIds: string[]
  onNavigate: (point: Point) => void
}) {
  const dragging = useRef(false)
  if (!items.length || viewport.width <= 0 || viewport.height <= 0) return null
  const worldViewport = viewportWorldRect(camera, viewport.width, viewport.height)
  const projection = minimapProjection(items, worldViewport, WIDTH, HEIGHT, PADDING)
  if (!projection) return null
  const selected = new Set(selectedIds)
  const anchors = new Map(items.map(item => [
    item.id, { x: item.x + item.width / 2, y: item.y + item.height / 2 },
  ]))
  const pointAt = (event: PointerEvent<HTMLButtonElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    const x = ((event.clientX - rect.left) / Math.max(1, rect.width)) * WIDTH
    const y = ((event.clientY - rect.top) / Math.max(1, rect.height)) * HEIGHT
    return unprojectMinimap(projection, x, y)
  }
  const release = (event: PointerEvent<HTMLButtonElement>) => {
    dragging.current = false
    try { event.currentTarget.releasePointerCapture?.(event.pointerId) } catch { /* capture already gone */ }
  }
  const viewportPoint = projectMinimap(projection, worldViewport.x, worldViewport.y)
  return <button type="button" className="board-minimap"
    aria-label="Board minimap. Click or drag to move the view." title="Minimap (M)"
    onPointerDown={event => {
      if (event.button !== 0) return
      event.preventDefault()
      event.stopPropagation()
      dragging.current = true
      event.currentTarget.setPointerCapture?.(event.pointerId)
      onNavigate(pointAt(event))
    }}
    onPointerMove={event => {
      if (!dragging.current) return
      event.preventDefault()
      onNavigate(pointAt(event))
    }}
    onPointerUp={release}
    onPointerCancel={() => { dragging.current = false }}
    onClick={event => {
      if (event.detail !== 0) return
      onNavigate({
        x: projection.minX + (projection.maxX - projection.minX) / 2,
        y: projection.minY + (projection.maxY - projection.minY) / 2,
      })
    }}>
    <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} width={WIDTH} height={HEIGHT} aria-hidden="true" focusable="false">
      <rect className="board-minimap-frame" x="0.5" y="0.5" width={WIDTH - 1} height={HEIGHT - 1} rx="8" />
      {links.map(link => {
        const from = anchors.get(link.from)
        const to = anchors.get(link.to)
        if (!from || !to) return null
        const a = projectMinimap(projection, from.x, from.y)
        const b = projectMinimap(projection, to.x, to.y)
        return <line key={link.id} className="board-minimap-link" x1={a.x} y1={a.y} x2={b.x} y2={b.y} />
      })}
      {items.map(item => {
        const point = projectMinimap(projection, item.x, item.y)
        return <rect key={item.id} className="board-minimap-item" data-kind={item.kind}
          data-selected={selected.has(item.id) || undefined}
          x={point.x} y={point.y}
          width={Math.max(2, item.width * projection.scale)}
          height={Math.max(2, item.height * projection.scale)} rx="2" />
      })}
      <rect className="board-minimap-viewport" x={viewportPoint.x} y={viewportPoint.y}
        width={Math.max(4, worldViewport.width * projection.scale)}
        height={Math.max(4, worldViewport.height * projection.scale)} rx="2" />
    </svg>
  </button>
}
