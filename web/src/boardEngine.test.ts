import { expect, test } from 'vitest'
import {
  contentFits, fitCamera, itemPosition, marqueeRect, minimapProjection, projectMinimap, resizePatch,
  routeLink, routeToPoint, screenToWorld, selectInMarquee, snapMoveDelta, snapValue, SpatialGrid,
  unprojectMinimap, viewportWorldRect, visibleItems, worldToScreen, zoomAround,
} from './boardEngine'

const card = (id: string, x: number, y: number, width = 200, height = 120, kind: 'card' | 'frame' = 'card') =>
  ({ id, kind, x, y, width, height })

const rect = (x: number, y: number, width: number, height: number) => ({ x, y, width, height })

test('zoomAround keeps the world point under the pointer fixed and clamps the scale', () => {
  const camera = { x: 100, y: 50, scale: 1 }
  const before = screenToWorld(camera, 400, 300)
  const next = zoomAround(camera, 2, 400, 300)
  const after = screenToWorld(next, 400, 300)
  expect(next.scale).toBe(2)
  expect(after.x).toBeCloseTo(before.x, 6)
  expect(after.y).toBeCloseTo(before.y, 6)
  expect(zoomAround(camera, 100, 0, 0).scale).toBe(2.5)
  expect(zoomAround(camera, 0.01, 0, 0).scale).toBe(0.25)
  const point = worldToScreen({ x: 60, y: 20, scale: 1.5 }, 120, 80)
  expect(point).toEqual({ x: 240, y: 140 })
  expect(viewportWorldRect(camera, 800, 600)).toEqual(rect(-100, -50, 800, 600))
})

test('fitCamera centers the board inside its safe insets and respects the phone floor', () => {
  const items = [card('a', 0, 0), card('b', 1800, 0)]
  const fitted = fitCamera({ width: 1200, height: 800 }, items)
  expect(fitted.scale).toBeCloseTo((1200 - 96) / 2000, 6)
  expect(fitted.x).toBeCloseTo(48, 6)
  expect(fitted.y).toBeGreaterThan(0)
  expect(fitCamera({ width: 390, height: 844 }, items).scale).toBe(0.45)
  expect(fitCamera({ width: 1200, height: 800 }, [])).toEqual({ x: 0, y: 0, scale: 1 })
  expect(contentFits({ width: 1200, height: 800 }, [card('near', 80, 130)])).toBe(true)
  expect(contentFits({ width: 1200, height: 800 }, items)).toBe(false)
})

test('itemPosition finds a non-overlapping slot next to the requested point', () => {
  const existing = [card('a', 0, 0, 200, 120)]
  expect(itemPosition(existing, 0, 0, 200, 120)).toEqual({ x: 0, y: -144 })
  expect(itemPosition([], 40, 60, 200, 120)).toEqual({ x: 40, y: 60 })
})

test('grid snapping rounds move deltas and sizes without changing relative spacing', () => {
  expect(snapValue(13)).toBe(16)
  expect(snapValue(11)).toBe(8)
  expect(snapMoveDelta(card('lead', 70, 150), 30, -27, true)).toEqual({ dx: 34, dy: -30 })
  expect(snapMoveDelta(card('lead', 70, 150), 30, -27, false)).toEqual({ dx: 30, dy: -27 })
  expect(resizePatch(card('lead', 0, 0, 235, 148), 30, 27, true)).toEqual({ width: 264, height: 176 })
  expect(resizePatch(card('lead', 0, 0, 235, 148), -500, -500, true)).toEqual({ width: 160, height: 104 })
})

test('marquee selection uses a normalized rectangle and skips background frames', () => {
  expect(marqueeRect({ x: 300, y: 200 }, { x: 100, y: 50 })).toEqual(rect(100, 50, 200, 150))
  const items = [
    card('a', 0, 0), card('frame', -100, -100, 800, 600, 'frame'),
    card('b', 150, 150), card('far', 2000, 2000),
  ]
  expect(selectInMarquee(items, rect(120, 120, 250, 200))).toEqual(['b'])
  expect(selectInMarquee(items, rect(-200, -200, 1000, 900))).toEqual(['a', 'b'])
  expect(selectInMarquee(items, rect(-200, -200, 1000, 900), true)).toEqual(['a', 'frame', 'b'])
  expect(selectInMarquee(items, rect(10, 10, 0, 0))).toEqual([])
})

test('the spatial grid query agrees with a brute-force scan across cells and negative space', () => {
  const items = [
    card('a', -20, -40), card('b', 520, 10), card('c', 900, 900), card('d', 120, 60),
  ]
  const grid = new SpatialGrid(items, 256)
  expect(grid.query(rect(-30, -50, 200, 150)).map(item => item.id)).toEqual(['a', 'd'])
  expect(grid.query(rect(500, 0, 500, 200)).map(item => item.id)).toEqual(['b'])
  expect(grid.query(rect(0, 0, 1000, 1000)).map(item => item.id)).toEqual(['a', 'b', 'c', 'd'])
  expect(grid.query(rect(0, 0, 0, 0))).toEqual([])
  const visible = visibleItems(items, { x: 0, y: 0, scale: 1 }, { width: 700, height: 500 })
  expect(visible.map(item => item.id)).toEqual(['a', 'b', 'd'])
  expect(visibleItems(items, { x: 0, y: 0, scale: 1 }, { width: 700, height: 500 }, 250).length).toBe(3)
})

test('link routing chooses facing edges, curves between them, and puts the label on the path', () => {
  const horizontal = routeLink(card('a', 0, 0, 100, 60), card('b', 260, 0, 100, 60))
  expect(horizontal.path).toBe('M100,30 C167.2,30 192.8,30 260,30')
  expect(horizontal.label).toEqual({ x: 180, y: 20 })

  const vertical = routeLink(card('a', 0, 0, 100, 60), card('b', 0, 220, 100, 60))
  expect(vertical.path).toBe('M50,60 C50,127.2 50,152.8 50,220')
  expect(vertical.label.y).toBe(130)

  const reverse = routeLink(card('a', 300, 0, 100, 60), card('b', 0, 0, 100, 60))
  expect(reverse.source).toEqual({ x: 300, y: 30 })
  expect(reverse.target).toEqual({ x: 100, y: 30 })
  const down = routeToPoint(card('a', 0, 0, 100, 60), { x: 50, y: 260 })
  expect(down.startsWith('M50,60 C50,175 50,202.5')).toBe(true)
  expect(down.endsWith(' 50,260')).toBe(true)
})

test('minimap projection fits content and the viewport, then round-trips world coordinates', () => {
  const items = [card('a', 0, 0), card('b', 800, 400)]
  const projection = minimapProjection(items, rect(-100, -50, 500, 300), 160, 108)!
  expect(projection.minX).toBeLessThan(-100)
  expect(projection.maxX).toBeGreaterThan(1000)
  const point = projectMinimap(projection, 240, 170)
  expect(point.x).toBeGreaterThanOrEqual(8)
  expect(point.x).toBeLessThanOrEqual(152)
  expect(point.y).toBeGreaterThanOrEqual(8)
  expect(point.y).toBeLessThanOrEqual(100)
  const roundTrip = unprojectMinimap(projection, point.x, point.y)
  expect(roundTrip.x).toBeCloseTo(240, 6)
  expect(roundTrip.y).toBeCloseTo(170, 6)
  expect(minimapProjection([], null, 160, 108)).toBeNull()
})
