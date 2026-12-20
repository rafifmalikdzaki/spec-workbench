import { useId } from 'react'
import type { Card, Link } from './workspace'
import { routeLink, routeToPoint, type Point } from './boardEngine'

export function BoardConnections({ items, links, selectedIds = [], connectionStart, connectPoint }: {
  items: Card[]
  links: Link[]
  selectedIds?: string[]
  connectionStart?: string
  connectPoint?: Point | null
}) {
  const marker = useId()
  const anchors = new Map(items.map(item => [item.id, item]))
  const highlighted = new Set(selectedIds)
  if (connectionStart) highlighted.add(connectionStart)
  const active = (link: Link) => highlighted.has(link.from) || highlighted.has(link.to)
  const source = connectionStart ? anchors.get(connectionStart) : undefined
  return <svg className="board-wires" aria-hidden="true">
    <defs>
      <marker id={`${marker}-wire`} viewBox="0 0 8 8" refX="7.4" refY="4" markerWidth="6" markerHeight="6" orient="auto">
        <polygon points="0,0 8,4 0,8" />
      </marker>
      <marker id={`${marker}-active`} data-active viewBox="0 0 8 8" refX="7.4" refY="4" markerWidth="6" markerHeight="6" orient="auto">
        <polygon points="0,0 8,4 0,8" />
      </marker>
    </defs>
    {links.map(link => {
      const from = anchors.get(link.from)
      const to = anchors.get(link.to)
      if (!from || !to) return null
      const geometry = routeLink(from, to)
      const isActive = active(link)
      const labelWidth = link.label ? Math.max(30, link.label.length * 6.4 + 16) : 0
      return <g key={link.id} className="board-wire-group" data-active={isActive || undefined}>
        <path className="board-wire" d={geometry.path}
          markerEnd={`url(#${marker}-${isActive ? 'active' : 'wire'})`} />
        {link.label && <g className="board-wire-label" transform={`translate(${geometry.label.x} ${geometry.label.y})`}>
          <rect x={-labelWidth / 2} y="-10" width={labelWidth} height="20" rx="10" />
          <text textAnchor="middle" dominantBaseline="central">{link.label}</text>
        </g>}
      </g>
    })}
    {source && connectPoint && <path className="board-wire-preview" d={routeToPoint(source, connectPoint)} />}
  </svg>
}
