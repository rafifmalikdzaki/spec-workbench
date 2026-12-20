import {
  DOT_STEP,
  routeLink,
  routeToPoint,
  SpatialGrid,
  viewportWorldRect,
  type Box,
  type Point,
  type Rect,
} from '../boardEngine'
import type { Camera } from '../workspace'
import type { AnchorSide, Scene, SceneConnector, SceneNode } from './scene'

export type ConnectorStyle = 'curved' | 'straight' | 'elbow'

export type RoutedConnector = {
  style: ConnectorStyle
  source: Point
  target: Point
  from: Point
  to: Point
  points: Point[]
  path: string
  label: Point
  controlPoints: Point[]
}

export const ANCHOR_SIDES: readonly AnchorSide[] = ['top', 'right', 'bottom', 'left']

export const CANVAS_COLORS = {
  paper: '#faf9f5',
  paperEdge: '#d5d0c3',
  ink: '#191919',
  canvasBg: '#151412',
  chrome: '#10100f',
  panel: '#1b1917',
  island: '#1a1816',
  edge: '#34312c',
  hairline: '#292622',
  text: '#f0eee6',
  muted: '#a8a296',
  control: '#7c7467',
  clay: '#d98b6f',
  clayStrong: '#9c4c34',
  clayHighlight: '#cc785c',
  wire: '#847b6c',
  wireLabelEdge: '#3e3a33',
  dot: '#36312b',
  frameEdge: '#5b544a',
  marqueeFill: 'rgba(217, 139, 111, 0.12)',
} as const

export const PAPER = CANVAS_COLORS.paper
export const PAPER_EDGE = CANVAS_COLORS.paperEdge
export const INK = CANVAS_COLORS.ink
export const CLAY = CANVAS_COLORS.clay
export const CLAY_STRONG = CANVAS_COLORS.clayStrong

export const KIND_TILE_COLORS: Record<SceneNode['kind'], string> = {
  note: '#f0e5c8',
  card: '#f6e1d6',
  mermaid: '#e7dff0',
  frame: '#34312c',
  link: '#dce7d6',
}

export const PORT_RADIUS = 4.5
export const RESIZE_GRIP_RADIUS = 10
export const CULL_THRESHOLD = 120
export const CULL_MARGIN = 800

const TITLE_FONT = '650 12.8px system-ui, sans-serif'
const BODY_FONT = '12.5px system-ui, sans-serif'
const LABEL_FONT = '11px ui-monospace, SFMono-Regular, Consolas, monospace'
const LINE_HEIGHT = 19
const round2 = (value: number) => Math.round(value * 100) / 100

export function anchorPoint(box: Box, side: AnchorSide): Point {
  if (side === 'top') return { x: box.x + box.width / 2, y: box.y }
  if (side === 'bottom') return { x: box.x + box.width / 2, y: box.y + box.height }
  if (side === 'left') return { x: box.x, y: box.y + box.height / 2 }
  return { x: box.x + box.width, y: box.y + box.height / 2 }
}

export function sideNormal(side: AnchorSide): Point {
  if (side === 'top') return { x: 0, y: -1 }
  if (side === 'bottom') return { x: 0, y: 1 }
  if (side === 'left') return { x: -1, y: 0 }
  return { x: 1, y: 0 }
}

function sameBox(a: Box, b: Box): boolean {
  return a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height
}

function cubicAt(source: Point, c1: Point, c2: Point, target: Point, t: number): Point {
  const u = 1 - t
  return {
    x: u * u * u * source.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * target.x,
    y: u * u * u * source.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * target.y,
  }
}

function sampleCubic(source: Point, c1: Point, c2: Point, target: Point, segments = 32): Point[] {
  const points: Point[] = []
  for (let index = 0; index <= segments; index++) {
    points.push(index === segments ? { ...target } : cubicAt(source, c1, c2, target, index / segments))
  }
  points[0] = { ...source }
  return points
}

function cubicPath(source: Point, c1: Point, c2: Point, target: Point): string {
  return `M${round2(source.x)},${round2(source.y)} C${round2(c1.x)},${round2(c1.y)} ${round2(c2.x)},${round2(c2.y)} ${round2(target.x)},${round2(target.y)}`
}

function polylinePath(points: Point[]): string {
  return points.map((point, index) => `${index === 0 ? 'M' : 'L'}${round2(point.x)},${round2(point.y)}`).join(' ')
}

function parseCubicPath(path: string): { source: Point; c1: Point; c2: Point; target: Point } | null {
  const numbers = path.match(/-?\d+(?:\.\d+)?/g)
  if (!numbers || numbers.length < 8) return null
  const values = numbers.slice(0, 8).map(Number)
  return {
    source: { x: values[0], y: values[1] },
    c1: { x: values[2], y: values[3] },
    c2: { x: values[4], y: values[5] },
    target: { x: values[6], y: values[7] },
  }
}

function reachFor(source: Point, target: Point, fromNormal: Point): number {
  const along = fromNormal.x !== 0 ? Math.abs(target.x - source.x) : Math.abs(target.y - source.y)
  const across = fromNormal.x !== 0 ? Math.abs(target.y - source.y) : Math.abs(target.x - source.x)
  return Math.max(36, Math.min(170, along * 0.42 + across * 0.08))
}

function clockwiseNormal(normal: Point): Point {
  return { x: -normal.y, y: normal.x }
}

function selfCurveControls(
  box: Box, fromSide: AnchorSide, toSide: AnchorSide, source: Point, target: Point,
): [Point, Point] {
  const fromNormal = sideNormal(fromSide)
  const toNormal = sideNormal(toSide)
  const reach = Math.max(56, Math.min(190, Math.max(box.width, box.height) * 0.45))
  if (fromSide === toSide) {
    const perp = clockwiseNormal(fromNormal)
    return [
      { x: source.x + fromNormal.x * reach + perp.x * reach * 0.9, y: source.y + fromNormal.y * reach + perp.y * reach * 0.9 },
      { x: target.x + toNormal.x * reach - perp.x * reach * 0.9, y: target.y + toNormal.y * reach - perp.y * reach * 0.9 },
    ]
  }
  if (fromNormal.x === -toNormal.x && fromNormal.y === -toNormal.y) {
    const horizontalPair = fromNormal.x !== 0
    const perp = horizontalPair
      ? { x: 0, y: fromSide === 'right' ? -1 : 1 }
      : { x: fromSide === 'bottom' ? 1 : -1, y: 0 }
    const push = reach + (horizontalPair ? box.height : box.width) * 0.45
    return [
      { x: source.x + fromNormal.x * reach + perp.x * push, y: source.y + fromNormal.y * reach + perp.y * push },
      { x: target.x + toNormal.x * reach + perp.x * push, y: target.y + toNormal.y * reach + perp.y * push },
    ]
  }
  return [
    { x: source.x + fromNormal.x * reach, y: source.y + fromNormal.y * reach },
    { x: target.x + toNormal.x * reach, y: target.y + toNormal.y * reach },
  ]
}

function dedupePoints(points: Point[]): Point[] {
  return points.filter((point, index) => index === 0 || point.x !== points[index - 1].x || point.y !== points[index - 1].y)
}

function pointAtFraction(points: Point[], fraction: number): Point {
  if (points.length < 2) return { ...(points[0] ?? { x: 0, y: 0 }) }
  const lengths = points.slice(1).map((point, index) => Math.hypot(point.x - points[index].x, point.y - points[index].y))
  const total = lengths.reduce((sum, length) => sum + length, 0)
  if (total <= 0) return { ...points[0] }
  let remaining = total * fraction
  for (let index = 0; index < lengths.length; index++) {
    const length = lengths[index]
    if (remaining <= length) {
      const start = points[index]
      const end = points[index + 1]
      const t = length <= 0 ? 0 : remaining / length
      return { x: start.x + (end.x - start.x) * t, y: start.y + (end.y - start.y) * t }
    }
    remaining -= length
  }
  return { ...points[points.length - 1] }
}

function elbowPoints(
  fromBox: Box, toBox: Box, fromSide: AnchorSide, toSide: AnchorSide, source: Point, target: Point,
): Point[] {
  const fromNormal = sideNormal(fromSide)
  const toNormal = sideNormal(toSide)
  const reach = reachFor(source, target, fromNormal)
  if (sameBox(fromBox, toBox)) {
    if (fromSide === toSide) {
      const perp = clockwiseNormal(fromNormal)
      return dedupePoints([
        source,
        { x: source.x + fromNormal.x * reach, y: source.y + fromNormal.y * reach },
        { x: source.x + fromNormal.x * reach + perp.x * reach, y: source.y + fromNormal.y * reach + perp.y * reach },
        { x: source.x + perp.x * reach, y: source.y + perp.y * reach },
        target,
      ])
    }
    if (fromNormal.x === -toNormal.x && fromNormal.y === -toNormal.y) {
      const horizontalPair = fromNormal.x !== 0
      const perp = horizontalPair
        ? { x: 0, y: fromSide === 'right' ? -1 : 1 }
        : { x: fromSide === 'bottom' ? 1 : -1, y: 0 }
      const push = reach + (horizontalPair ? fromBox.height : fromBox.width) * 0.45
      return dedupePoints([
        source,
        { x: source.x + fromNormal.x * reach, y: source.y + fromNormal.y * reach },
        { x: source.x + fromNormal.x * reach + perp.x * push, y: source.y + fromNormal.y * reach + perp.y * push },
        { x: target.x + toNormal.x * reach + perp.x * push, y: target.y + toNormal.y * reach + perp.y * push },
        { x: target.x + toNormal.x * reach, y: target.y + toNormal.y * reach },
        target,
      ])
    }
    const fromH = fromNormal.x !== 0
    const toH = toNormal.x !== 0
    if (fromH !== toH) {
      const a = { x: source.x + fromNormal.x * reach, y: source.y + fromNormal.y * reach }
      const b = { x: target.x + toNormal.x * reach, y: target.y + toNormal.y * reach }
      const corner = fromH ? { x: a.x, y: b.y } : { x: b.x, y: a.y }
      return dedupePoints([source, a, corner, b, target])
    }
  }
  const fromHorizontal = fromNormal.x !== 0
  const toHorizontal = toNormal.x !== 0
  if (fromHorizontal && toHorizontal) {
    const midX = fromNormal.x !== toNormal.x
      ? (source.x + target.x) / 2
      : (fromNormal.x > 0 ? Math.max(source.x, target.x) + reach : Math.min(source.x, target.x) - reach)
    return dedupePoints([source, { x: midX, y: source.y }, { x: midX, y: target.y }, target])
  }
  if (!fromHorizontal && !toHorizontal) {
    const midY = fromNormal.y !== toNormal.y
      ? (source.y + target.y) / 2
      : (fromNormal.y > 0 ? Math.max(source.y, target.y) + reach : Math.min(source.y, target.y) - reach)
    return dedupePoints([source, { x: source.x, y: midY }, { x: target.x, y: midY }, target])
  }
  if (fromHorizontal) return dedupePoints([source, { x: target.x, y: source.y }, target])
  return dedupePoints([source, { x: source.x, y: target.y }, target])
}

function curvedRoute(source: Point, c1: Point, c2: Point, target: Point): RoutedConnector {
  const mid = cubicAt(source, c1, c2, target, 0.5)
  return {
    style: 'curved',
    source: { ...source },
    target: { ...target },
    from: { ...source },
    to: { ...target },
    points: sampleCubic(source, c1, c2, target),
    path: cubicPath(source, c1, c2, target),
    label: { x: round2(mid.x), y: round2(mid.y - 10) },
    controlPoints: [{ ...c1 }, { ...c2 }],
  }
}

export function routeConnector(
  fromBox: Box, toBox: Box, fromSide: AnchorSide, toSide: AnchorSide, style: ConnectorStyle = 'curved',
): RoutedConnector {
  const source = anchorPoint(fromBox, fromSide)
  const target = anchorPoint(toBox, toSide)
  if (style === 'curved') {
    if (sameBox(fromBox, toBox)) {
      const [c1, c2] = selfCurveControls(fromBox, fromSide, toSide, source, target)
      return curvedRoute(source, c1, c2, target)
    }
    const linked = routeLink(fromBox, toBox)
    const near = (a: Point, b: Point) => Math.abs(a.x - b.x) < 0.01 && Math.abs(a.y - b.y) < 0.01
    if (near(linked.source, source) && near(linked.target, target)) {
      const parsed = parseCubicPath(linked.path)
      if (parsed) {
        return {
          style: 'curved',
          source: parsed.source,
          target: parsed.target,
          from: { ...parsed.source },
          to: { ...parsed.target },
          points: sampleCubic(parsed.source, parsed.c1, parsed.c2, parsed.target),
          path: linked.path,
          label: { ...linked.label },
          controlPoints: [parsed.c1, parsed.c2],
        }
      }
    }
    const fromNormal = sideNormal(fromSide)
    const toNormal = sideNormal(toSide)
    const reach = reachFor(source, target, fromNormal)
    return curvedRoute(
      source,
      { x: source.x + fromNormal.x * reach, y: source.y + fromNormal.y * reach },
      { x: target.x + toNormal.x * reach, y: target.y + toNormal.y * reach },
      target,
    )
  }
  if (style === 'straight') {
    const points = dedupePoints([source, target])
    return {
      style,
      source: { ...source },
      target: { ...target },
      from: { ...source },
      to: { ...target },
      points,
      path: polylinePath(points),
      label: points.length > 1
        ? { x: (source.x + target.x) / 2, y: (source.y + target.y) / 2 }
        : { ...source },
      controlPoints: [],
    }
  }
  const points = elbowPoints(fromBox, toBox, fromSide, toSide, source, target)
  return {
    style,
    source: { ...source },
    target: { ...target },
    from: { ...source },
    to: { ...target },
    points,
    path: polylinePath(points),
    label: pointAtFraction(points, 0.5),
    controlPoints: [],
  }
}

export function routeSceneConnector(
  connector: SceneConnector, nodesById: ReadonlyMap<string, SceneNode>,
): RoutedConnector | null {
  const fromNode = connector.from.kind === 'node' ? nodesById.get(connector.from.nodeId) : undefined
  const toNode = connector.to.kind === 'node' ? nodesById.get(connector.to.nodeId) : undefined
  if (connector.from.kind === 'node' && !fromNode) return null
  if (connector.to.kind === 'node' && !toNode) return null
  if (fromNode && toNode && connector.from.kind === 'node' && connector.to.kind === 'node') {
    return routeConnector(fromNode, toNode, connector.from.side, connector.to.side, 'curved')
  }
  if (fromNode && connector.to.kind === 'point') {
    const parsed = parseCubicPath(routeToPoint(fromNode, connector.to))
    return parsed ? curvedRoute(parsed.source, parsed.c1, parsed.c2, parsed.target) : null
  }
  if (toNode && connector.from.kind === 'point') {
    const parsed = parseCubicPath(routeToPoint(toNode, connector.from))
    return parsed ? curvedRoute(parsed.target, parsed.c2, parsed.c1, parsed.source) : null
  }
  if (connector.from.kind === 'point' && connector.to.kind === 'point') {
    const source = { x: connector.from.x, y: connector.from.y }
    const target = { x: connector.to.x, y: connector.to.y }
    return {
      style: 'straight',
      source: { ...source },
      target: { ...target },
      from: { ...source },
      to: { ...target },
      points: dedupePoints([source, target]),
      path: polylinePath(dedupePoints([source, target])),
      label: { x: (source.x + target.x) / 2, y: (source.y + target.y) / 2 },
      controlPoints: [],
    }
  }
  return null
}

export type DrawSceneOptions = {
  selectedIds?: Iterable<string>
  hoverId?: string | null
  connectFromId?: string | null
  marquee?: Rect | null
  pinnedIds?: Iterable<string>
  pixelRatio?: number
}

function roundedRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, width: number, height: number, radius: number) {
  const r = Math.max(0, Math.min(radius, width / 2, height / 2))
  ctx.beginPath()
  ctx.moveTo(x + r, y)
  ctx.lineTo(x + width - r, y)
  ctx.quadraticCurveTo(x + width, y, x + width, y + r)
  ctx.lineTo(x + width, y + height - r)
  ctx.quadraticCurveTo(x + width, y + height, x + width - r, y + height)
  ctx.lineTo(x + r, y + height)
  ctx.quadraticCurveTo(x, y + height, x, y + height - r)
  ctx.lineTo(x, y + r)
  ctx.quadraticCurveTo(x, y, x + r, y)
  ctx.closePath()
}

function truncateText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
  if (maxWidth <= 0) return ''
  if (ctx.measureText(text).width <= maxWidth) return text
  let end = text.length
  while (end > 0 && ctx.measureText(`${text.slice(0, end)}…`).width > maxWidth) end--
  return end === 0 ? '' : `${text.slice(0, end)}…`
}

function wrapText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string[] {
  const lines: string[] = []
  for (const paragraph of text.split('\n')) {
    if (!paragraph) {
      lines.push('')
      continue
    }
    let current = ''
    const flushWord = (word: string) => {
      let rest = word
      while (ctx.measureText(rest).width > maxWidth) {
        let cut = 1
        while (cut < rest.length && ctx.measureText(rest.slice(0, cut + 1)).width <= maxWidth) cut++
        if (current) {
          lines.push(current)
          current = ''
        }
        lines.push(rest.slice(0, cut))
        rest = rest.slice(cut)
      }
      current = rest
    }
    for (const word of paragraph.split(/\s+/).filter(Boolean)) {
      const candidate = current ? `${current} ${word}` : word
      if (ctx.measureText(candidate).width <= maxWidth) {
        current = candidate
      } else {
        if (current) lines.push(current)
        flushWord(word)
      }
    }
    if (current || !paragraph) lines.push(current)
  }
  return lines
}

function drawNodeBody(ctx: CanvasRenderingContext2D, node: SceneNode) {
  const isFrame = node.kind === 'frame'
  ctx.save()
  roundedRectPath(ctx, node.x, node.y, node.width, node.height, isFrame ? 14 : 12)
  if (isFrame) {
    ctx.fillStyle = CANVAS_COLORS.panel
    ctx.fill()
    ctx.strokeStyle = CANVAS_COLORS.frameEdge
    ctx.lineWidth = 1
    ctx.setLineDash([10, 7])
    ctx.stroke()
    ctx.setLineDash([])
  } else {
    ctx.fillStyle = CANVAS_COLORS.paper
    ctx.fill()
    ctx.strokeStyle = CANVAS_COLORS.paperEdge
    ctx.lineWidth = 1
    ctx.stroke()
  }

  roundedRectPath(ctx, node.x + 12, node.y + 9, 22, 22, 7)
  ctx.fillStyle = KIND_TILE_COLORS[node.kind]
  ctx.fill()

  roundedRectPath(ctx, node.x, node.y, node.width, node.height, isFrame ? 14 : 12)
  ctx.clip()

  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.font = TITLE_FONT
  ctx.fillStyle = isFrame ? CANVAS_COLORS.text : CANVAS_COLORS.ink
  const title = truncateText(ctx, node.title, Math.max(0, node.width - 42 - 12))
  if (title) ctx.fillText(title, node.x + 42, node.y + 20)

  if (node.text) {
    ctx.font = BODY_FONT
    ctx.fillStyle = isFrame ? CANVAS_COLORS.muted : CANVAS_COLORS.ink
    const maxLines = Math.max(0, Math.floor((node.height - 52) / LINE_HEIGHT))
    const lines = wrapText(ctx, node.text, Math.max(0, node.width - 24)).slice(0, maxLines)
    lines.forEach((line, index) => {
      if (line) ctx.fillText(line, node.x + 12, node.y + 40 + 18 + index * LINE_HEIGHT)
    })
  }
  ctx.restore()
}

function drawArrowhead(ctx: CanvasRenderingContext2D, tip: Point, from: Point, color: string) {
  const dx = tip.x - from.x
  const dy = tip.y - from.y
  const length = Math.hypot(dx, dy)
  if (length <= 0) return
  const ux = dx / length
  const uy = dy / length
  const baseX = tip.x - ux * 10
  const baseY = tip.y - uy * 10
  ctx.beginPath()
  ctx.moveTo(tip.x, tip.y)
  ctx.lineTo(baseX - uy * 4.5, baseY + ux * 4.5)
  ctx.lineTo(baseX + uy * 4.5, baseY - ux * 4.5)
  ctx.closePath()
  ctx.fillStyle = color
  ctx.fill()
}

function endpointTangentFrom(routed: RoutedConnector): Point {
  if (routed.style === 'curved' && routed.controlPoints.length === 2) return routed.controlPoints[1]
  const previous = routed.points[routed.points.length - 2] ?? routed.source
  return previous
}

export function drawScene(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  camera: Camera,
  viewport: { width: number; height: number },
  options: DrawSceneOptions = {},
) {
  const selectedIds = new Set(options.selectedIds ?? [])
  const pinnedIds = new Set(options.pinnedIds ?? [])
  const pixelRatio = options.pixelRatio && options.pixelRatio > 0 ? options.pixelRatio : 1
  const nodesById = new Map(scene.nodes.map(node => [node.id, node]))

  ctx.save()
  ctx.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0)
  ctx.fillStyle = CANVAS_COLORS.canvasBg
  ctx.fillRect(0, 0, viewport.width, viewport.height)

  const dotStep = Math.max(6, DOT_STEP * camera.scale)
  const dotOffsetX = ((camera.x % dotStep) + dotStep) % dotStep
  const dotOffsetY = ((camera.y % dotStep) + dotStep) % dotStep
  ctx.beginPath()
  ctx.fillStyle = CANVAS_COLORS.dot
  for (let x = dotOffsetX; x <= viewport.width; x += dotStep) {
    for (let y = dotOffsetY; y <= viewport.height; y += dotStep) {
      ctx.moveTo(x + 1, y)
      ctx.arc(x, y, 1, 0, Math.PI * 2)
    }
  }
  ctx.fill()

  ctx.translate(camera.x, camera.y)
  ctx.scale(camera.scale, camera.scale)

  const drawnIds = new Set<string>()
  if (scene.nodes.length > CULL_THRESHOLD) {
    const visible = new SpatialGrid(scene.nodes).query(
      viewportWorldRect(camera, viewport.width, viewport.height, CULL_MARGIN),
    )
    for (const node of visible) drawnIds.add(node.id)
    for (const node of scene.nodes) {
      if (selectedIds.has(node.id) || pinnedIds.has(node.id)) drawnIds.add(node.id)
    }
  } else {
    for (const node of scene.nodes) drawnIds.add(node.id)
  }

  for (const node of scene.nodes) {
    if (node.kind === 'frame' && drawnIds.has(node.id)) drawNodeBody(ctx, node)
  }

  for (const connector of scene.connectors) {
    const routed = routeSceneConnector(connector, nodesById)
    if (!routed) continue
    const endpointIds = [connector.from, connector.to].flatMap(endpoint => endpoint.kind === 'node' ? [endpoint.nodeId] : [])
    const active = endpointIds.some(id => selectedIds.has(id) || id === options.connectFromId)
    const color = active ? CANVAS_COLORS.clay : CANVAS_COLORS.wire
    ctx.beginPath()
    ctx.moveTo(routed.source.x, routed.source.y)
    if (routed.style === 'curved' && routed.controlPoints.length === 2) {
      ctx.bezierCurveTo(
        routed.controlPoints[0].x, routed.controlPoints[0].y,
        routed.controlPoints[1].x, routed.controlPoints[1].y,
        routed.target.x, routed.target.y,
      )
    } else {
      for (const point of routed.points.slice(1)) ctx.lineTo(point.x, point.y)
    }
    ctx.strokeStyle = color
    ctx.lineWidth = active ? 2.2 : 1.8
    ctx.lineCap = 'round'
    ctx.stroke()
    drawArrowhead(ctx, routed.target, endpointTangentFrom(routed), color)

    if (connector.label) {
      ctx.font = LABEL_FONT
      const labelWidth = Math.max(30, ctx.measureText(connector.label).width + 16)
      roundedRectPath(ctx, routed.label.x - labelWidth / 2, routed.label.y - 10, labelWidth, 20, 10)
      ctx.fillStyle = CANVAS_COLORS.panel
      ctx.fill()
      ctx.strokeStyle = active ? CANVAS_COLORS.control : CANVAS_COLORS.wireLabelEdge
      ctx.lineWidth = 1
      ctx.stroke()
      ctx.fillStyle = CANVAS_COLORS.text
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(connector.label, routed.label.x, routed.label.y)
    }
  }

  for (const node of scene.nodes) {
    if (node.kind !== 'frame' && drawnIds.has(node.id)) drawNodeBody(ctx, node)
  }

  for (const node of scene.nodes) {
    if (!selectedIds.has(node.id) || !drawnIds.has(node.id)) continue
    roundedRectPath(ctx, node.x - 3, node.y - 3, node.width + 6, node.height + 6, node.kind === 'frame' ? 17 : 15)
    ctx.strokeStyle = CANVAS_COLORS.clay
    ctx.lineWidth = 2
    ctx.stroke()
  }

  const portNodeIds = new Set([...selectedIds])
  if (options.hoverId) portNodeIds.add(options.hoverId)
  if (options.connectFromId) portNodeIds.add(options.connectFromId)
  for (const node of scene.nodes) {
    if (node.kind === 'frame' || !portNodeIds.has(node.id) || !drawnIds.has(node.id)) continue
    for (const side of ANCHOR_SIDES) {
      const point = anchorPoint(node, side)
      ctx.beginPath()
      ctx.arc(point.x, point.y, PORT_RADIUS, 0, Math.PI * 2)
      ctx.fillStyle = CANVAS_COLORS.clay
      ctx.fill()
    }
  }

  if (selectedIds.size === 1) {
    const [onlyId] = selectedIds
    const node = nodesById.get(onlyId)
    if (node && node.kind !== 'frame' && drawnIds.has(node.id)) {
      const centre = { x: node.x + node.width - 15, y: node.y + node.height - 15 }
      ctx.beginPath()
      ctx.arc(centre.x, centre.y, RESIZE_GRIP_RADIUS, 0, Math.PI * 2)
      ctx.fillStyle = CANVAS_COLORS.panel
      ctx.fill()
      ctx.strokeStyle = CANVAS_COLORS.paperEdge
      ctx.lineWidth = 1
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(centre.x - 3.5, centre.y + 3.5)
      ctx.lineTo(centre.x + 3.5, centre.y - 3.5)
      ctx.strokeStyle = CANVAS_COLORS.text
      ctx.lineWidth = 1.5
      ctx.stroke()
    }
  }

  if (options.marquee && options.marquee.width > 0 && options.marquee.height > 0) {
    ctx.beginPath()
    ctx.rect(options.marquee.x, options.marquee.y, options.marquee.width, options.marquee.height)
    ctx.fillStyle = CANVAS_COLORS.marqueeFill
    ctx.fill()
    ctx.strokeStyle = CANVAS_COLORS.clay
    ctx.lineWidth = camera.scale > 0 ? 1 / camera.scale : 1
    ctx.stroke()
  }

  ctx.restore()
}
