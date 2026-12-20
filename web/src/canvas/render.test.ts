import { expect, test } from 'vitest'
import { routeLink, type Box, type Point } from '../boardEngine'
import type { Camera } from '../workspace'
import {
  anchorPoint,
  CANVAS_COLORS,
  CULL_THRESHOLD,
  drawScene,
  PORT_RADIUS,
  RESIZE_GRIP_RADIUS,
  routeConnector,
} from './render'
import type { Scene, SceneNode } from './scene'
import { DEFAULT_LAYER_ID } from './scene'

type RecordedCall = {
  method: string
  args: unknown[]
  fillStyle: string
  strokeStyle: string
  lineWidth: number
  font: string
}

class FakeContext {
  fillStyle = ''
  strokeStyle = ''
  lineWidth = 1
  font = ''
  textAlign = ''
  textBaseline = ''
  globalAlpha = 1
  lineCap = ''
  calls: RecordedCall[] = []

  private record(method: string, args: unknown[]) {
    this.calls.push({ method, args, fillStyle: this.fillStyle, strokeStyle: this.strokeStyle, lineWidth: this.lineWidth, font: this.font })
  }

  save() { this.record('save', []) }
  restore() { this.record('restore', []) }
  setTransform(...args: number[]) { this.record('setTransform', args) }
  translate(...args: number[]) { this.record('translate', args) }
  scale(...args: number[]) { this.record('scale', args) }
  beginPath() { this.record('beginPath', []) }
  moveTo(...args: number[]) { this.record('moveTo', args) }
  lineTo(...args: number[]) { this.record('lineTo', args) }
  bezierCurveTo(...args: number[]) { this.record('bezierCurveTo', args) }
  quadraticCurveTo(...args: number[]) { this.record('quadraticCurveTo', args) }
  arc(...args: number[]) { this.record('arc', args) }
  closePath() { this.record('closePath', []) }
  rect(...args: number[]) { this.record('rect', args) }
  fill() { this.record('fill', []) }
  stroke() { this.record('stroke', []) }
  fillRect(...args: number[]) { this.record('fillRect', args) }
  strokeRect(...args: number[]) { this.record('strokeRect', args) }
  clip() { this.record('clip', []) }
  setLineDash(...args: unknown[]) { this.record('setLineDash', args) }
  fillText(...args: unknown[]) { this.record('fillText', args) }
  measureText(text: string) {
    const size = Number(this.font.match(/(\d+(?:\.\d+)?)px/)?.[1] ?? 12)
    return { width: text.length * size * 0.5 }
  }
}

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }

function makeNode(
  id: string, x: number, y: number,
  patch: Partial<SceneNode> = {},
): SceneNode {
  return {
    id, kind: 'card', title: id, text: `${id} body`, x, y, width: 235, height: 148, ref: null,
    layerId: DEFAULT_LAYER_ID, versions: { ...versions }, ...patch,
  }
}

function makeScene(nodes: SceneNode[], connectors: Scene['connectors'] = []): Scene {
  return {
    board: { id: 'board-1', title: 'Board', kind: 'study', revision: 1 },
    layers: [{ id: DEFAULT_LAYER_ID, name: 'Default' }],
    nodes,
    connectors,
    threads: [],
    retiredNodeIds: [],
    retiredConnectorIds: [],
  }
}

const camera: Camera = { x: 0, y: 0, scale: 1 }
const viewport = { width: 800, height: 600 }

function draw(scene: Scene, options: Parameters<typeof drawScene>[4] = {}, cam: Camera = camera) {
  const fake = new FakeContext()
  drawScene(fake as unknown as CanvasRenderingContext2D, scene, cam, viewport, options)
  return fake
}

function indexOf(fake: FakeContext, predicate: (call: RecordedCall) => boolean, from = 0): number {
  const index = fake.calls.findIndex((call, position) => position >= from && predicate(call))
  expect(index, 'expected a matching canvas call').toBeGreaterThanOrEqual(0)
  return index
}

const texts = (fake: FakeContext) => fake.calls.filter(call => call.method === 'fillText').map(call => String(call.args[0]))
const arcsWithRadius = (fake: FakeContext, radius: number) => fake.calls.filter(call => call.method === 'arc' && call.args[2] === radius)

test('drawScene draws dot grid, frames, connectors, nodes, selection, ports in order and supports the pixel ratio', () => {
  const movedCamera: Camera = { x: 10, y: 20, scale: 0.5 }
  const frame = makeNode('frame-1', -20, -20, { kind: 'frame', title: 'FrameTitle', width: 700, height: 500 })
  const a = makeNode('a', 50, 50, { title: 'Alpha' })
  const b = makeNode('b', 400, 50, { title: 'Beta' })
  const scene = makeScene([frame, a, b], [{
    id: 'link-1', label: 'feeds',
    from: { kind: 'node', nodeId: 'a', side: 'right' },
    to: { kind: 'node', nodeId: 'b', side: 'left' },
  }])
  const fake = draw(scene, {
    selectedIds: ['a'],
    hoverId: 'b',
    marquee: { x: 0, y: 0, width: 120, height: 80 },
    pixelRatio: 2,
  }, movedCamera)

  expect(fake.calls.find(call => call.method === 'setTransform')?.args).toEqual([2, 0, 0, 2, 0, 0])
  expect(fake.calls.find(call => call.method === 'translate')?.args).toEqual([10, 20])
  expect(fake.calls.find(call => call.method === 'scale')?.args).toEqual([0.5, 0.5])

  const dots = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.dot)
  const frameFill = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.panel, dots)
  const connectorStroke = indexOf(fake, call => call.method === 'stroke' && call.lineWidth === 2.2, frameFill)
  const arrowhead = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.clay, connectorStroke)
  const nodeFill = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.paper, arrowhead)
  const selection = indexOf(fake, call => call.method === 'stroke' && call.strokeStyle === CANVAS_COLORS.clay && call.lineWidth === 2, nodeFill)
  const portFill = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.clay, selection)
  const marqueeFill = indexOf(fake, call => call.method === 'fill' && call.fillStyle === CANVAS_COLORS.marqueeFill, portFill)

  expect(dots).toBeLessThan(frameFill)
  expect(frameFill).toBeLessThan(connectorStroke)
  expect(connectorStroke).toBeLessThan(arrowhead)
  expect(arrowhead).toBeLessThan(nodeFill)
  expect(nodeFill).toBeLessThan(selection)
  expect(selection).toBeLessThan(portFill)
  expect(portFill).toBeLessThan(marqueeFill)
  expect(texts(fake)).toContain('feeds')
  expect(texts(fake)).toContain('FrameTitle')
  expect(fake.calls.find(call => call.method === 'rect')?.args).toEqual([0, 0, 120, 80])
})

test('drawScene culls off-screen nodes only past the threshold and never culls selected or pinned nodes', () => {
  expect(CULL_THRESHOLD).toBe(120)
  const nodes = [
    makeNode('on', 50, 50, { title: 'OnscreenCard' }),
    makeNode('far', 5000, 5000, { title: 'FarawayCard' }),
    makeNode('selected-far', 6000, 6000, { title: 'SelectedFarCard' }),
    makeNode('pinned-far', 7000, 7000, { title: 'PinnedFarCard' }),
    ...Array.from({ length: CULL_THRESHOLD - 3 }, (_, index) => (
      makeNode(`filler-${index}`, 8000 + index * 300, 9000, { title: `FillerCard${index}` })
    )),
  ]
  expect(nodes.length).toBeGreaterThan(CULL_THRESHOLD)
  const fake = draw(makeScene(nodes), { selectedIds: ['selected-far'], pinnedIds: ['pinned-far'] })
  expect(texts(fake)).toContain('OnscreenCard')
  expect(texts(fake)).toContain('SelectedFarCard')
  expect(texts(fake)).toContain('PinnedFarCard')
  expect(texts(fake)).not.toContain('FarawayCard')
  expect(texts(fake)).not.toContain('FillerCard0')

  const small = draw(makeScene([
    makeNode('far-a', 5000, 5000, { title: 'SmallFarA' }),
    makeNode('far-b', 6000, 5000, { title: 'SmallFarB' }),
  ]))
  expect(texts(small)).toContain('SmallFarA')
  expect(texts(small)).toContain('SmallFarB')
})

test('ports render only for hovered, selected, and connect-source non-frame nodes', () => {
  const a = makeNode('a', 0, 0)
  const b = makeNode('b', 300, 0)
  const c = makeNode('c', 0, 300)
  const d = makeNode('d', 300, 300)
  const frame = makeNode('frame-1', 0, 0, { kind: 'frame', width: 700, height: 600 })
  const fake = draw(makeScene([frame, a, b, c, d]), {
    selectedIds: ['b', 'frame-1'],
    hoverId: 'a',
    connectFromId: 'c',
  })
  const centres = arcsWithRadius(fake, PORT_RADIUS).map(call => `${call.args[0]},${call.args[1]}`)
  const expected = [a, b, c].flatMap(node => (['top', 'right', 'bottom', 'left'] as const).map(side => {
    const point = anchorPoint(node, side)
    return `${point.x},${point.y}`
  }))
  expect(new Set(centres)).toEqual(new Set(expected))
  expect(centres).toHaveLength(12)
})

test('the resize grip appears only for a single selected non-frame node', () => {
  const a = makeNode('a', 100, 100)
  const b = makeNode('b', 400, 100)
  const frame = makeNode('frame-1', 0, 0, { kind: 'frame', width: 700, height: 500 })
  const scene = makeScene([frame, a, b])

  const single = draw(scene, { selectedIds: ['a'] })
  const grips = arcsWithRadius(single, RESIZE_GRIP_RADIUS)
  expect(grips).toHaveLength(1)
  expect(grips[0].args.slice(0, 2)).toEqual([a.x + a.width - 15, a.y + a.height - 15])

  expect(arcsWithRadius(draw(scene, { selectedIds: ['a', 'b'] }), RESIZE_GRIP_RADIUS)).toHaveLength(0)
  expect(arcsWithRadius(draw(scene, { selectedIds: ['frame-1'] }), RESIZE_GRIP_RADIUS)).toHaveLength(0)
  expect(arcsWithRadius(draw(scene), RESIZE_GRIP_RADIUS)).toHaveLength(0)
})

test('titles truncate to the box and body lines are clipped to the box', () => {
  const longTitle = 'A very long card title that cannot fit inside the available width'
  const node = makeNode('a', 40, 40, {
    title: longTitle,
    text: Array.from({ length: 30 }, () => 'alpha beta gamma delta').join('\n'),
    height: 104,
  })
  const fake = draw(makeScene([node]))
  const titleCalls = fake.calls.filter(call => call.method === 'fillText' && call.args[1] === node.x + 42)
  expect(titleCalls).toHaveLength(1)
  const drawnTitle = String(titleCalls[0].args[0])
  expect(drawnTitle.endsWith('…')).toBe(true)
  expect(drawnTitle.length).toBeLessThan(longTitle.length)

  const bodyCalls = fake.calls.filter(call => call.method === 'fillText' && call.args[1] === node.x + 12)
  expect(bodyCalls.length).toBeGreaterThan(0)
  expect(bodyCalls.length).toBeLessThanOrEqual(Math.floor((node.height - 52) / 19))
  for (const call of bodyCalls) {
    expect(Number(call.args[2])).toBeLessThanOrEqual(node.y + node.height)
  }

  const longWord = draw(makeScene([makeNode('w', 0, 0, { text: 'x'.repeat(240), height: 104 })]))
  const wordLines = longWord.calls.filter(call => call.method === 'fillText' && call.args[1] === 12)
  expect(wordLines.length).toBeGreaterThan(0)
  for (const call of wordLines) {
    expect(String(call.args[0]).length * 6.25).toBeLessThanOrEqual(235 - 24)
  }
})

function parseCubic(path: string) {
  const values = path.match(/-?\d+(?:\.\d+)?/g)?.map(Number) ?? []
  expect(values).toHaveLength(8)
  return {
    source: { x: values[0], y: values[1] },
    c1: { x: values[2], y: values[3] },
    c2: { x: values[4], y: values[5] },
    target: { x: values[6], y: values[7] },
  }
}

const box = (x: number, y: number, width = 100, height = 100): Box => ({ x, y, width, height })

test('routeConnector straight style joins the anchors and labels the midpoint', () => {
  const routed = routeConnector(box(0, 0), box(300, 0), 'right', 'left', 'straight')
  expect(routed.points).toEqual([{ x: 100, y: 50 }, { x: 300, y: 50 }])
  expect(routed.label).toEqual({ x: 200, y: 50 })
})

test('routeConnector elbow style uses axis-aligned segments with bends between the anchors', () => {
  const perpendicular = routeConnector(box(0, 0), box(300, 100), 'right', 'top', 'elbow')
  expect(perpendicular.points).toEqual([{ x: 100, y: 50 }, { x: 350, y: 50 }, { x: 350, y: 100 }])
  const facing = routeConnector(box(0, 0), box(300, 100), 'right', 'left', 'elbow')
  expect(facing.points[0]).toEqual({ x: 100, y: 50 })
  expect(facing.points[facing.points.length - 1]).toEqual({ x: 300, y: 150 })
  for (const routed of [perpendicular, facing]) {
    for (let index = 1; index < routed.points.length; index++) {
      const dx = routed.points[index].x - routed.points[index - 1].x
      const dy = routed.points[index].y - routed.points[index - 1].y
      expect(dx === 0 || dy === 0).toBe(true)
      expect(Math.abs(dx) + Math.abs(dy)).toBeGreaterThan(0)
    }
  }
})

test('routeConnector curved style reuses routeLink for facing sides', () => {
  const from = box(0, 0, 235, 148)
  const to = box(420, 80, 235, 148)
  const routed = routeConnector(from, to, 'right', 'left', 'curved')
  const linked = routeLink(from, to)
  expect(routed.path).toBe(linked.path)
  expect(routed.source).toEqual(linked.source)
  expect(routed.target).toEqual(linked.target)
  expect(routed.label).toEqual(linked.label)
  expect(routed.controlPoints).toEqual([parseCubic(linked.path).c1, parseCubic(linked.path).c2])
})

test('routeConnector curved control points leave each box on its anchor normal', () => {
  const routed = routeConnector(box(0, 0), box(300, 200), 'bottom', 'right', 'curved')
  const cubic = parseCubic(routed.path)
  expect(cubic.source).toEqual({ x: 50, y: 100 })
  expect(cubic.c1.y).toBeGreaterThan(cubic.source.y)
  expect(cubic.c1.x).toBe(cubic.source.x)
  expect(cubic.target).toEqual({ x: 400, y: 250 })
  expect(cubic.c2.x).toBeGreaterThan(cubic.target.x)
  expect(cubic.c2.y).toBe(cubic.target.y)
})

test('a self connector loops away from the box instead of collapsing to a point', () => {
  const self = box(100, 100, 200, 120)
  const sameSide = routeConnector(self, self, 'right', 'right', 'curved')
  expect(sameSide.controlPoints).toHaveLength(2)
  expect(sameSide.controlPoints[0]).not.toEqual(sameSide.controlPoints[1])
  const furthest = Math.max(...sameSide.points.map(point => Math.hypot(point.x - sameSide.source.x, point.y - sameSide.source.y)))
  expect(furthest).toBeGreaterThan(60)
  expect(sameSide.label).not.toEqual(sameSide.source)

  const opposite = routeConnector(self, self, 'right', 'left', 'curved')
  expect(opposite.points.some(point => point.y < self.y || point.x > self.x + self.width)).toBe(true)

  const perpendicular = routeConnector(self, self, 'right', 'top', 'elbow')
  expect(perpendicular.points.some(point => point.x > self.x + self.width || point.y < self.y)).toBe(true)
  for (let index = 1; index < perpendicular.points.length; index++) {
    const dx = perpendicular.points[index].x - perpendicular.points[index - 1].x
    const dy = perpendicular.points[index].y - perpendicular.points[index - 1].y
    expect(dx === 0 || dy === 0).toBe(true)
  }
})
