import { expect, test } from 'vitest'
import type { Camera } from '../workspace'
import { hitTest, nodesInRect, portAt } from './hitTest'
import type { Scene, SceneNode } from './scene'
import { DEFAULT_LAYER_ID } from './scene'

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }

function makeNode(id: string, x: number, y: number, patch: Partial<SceneNode> = {}): SceneNode {
  return {
    id, kind: 'card', title: id, text: '', x, y, width: 200, height: 120, ref: null,
    layerId: DEFAULT_LAYER_ID, versions: { ...versions }, ...patch,
  }
}

function sampleScene(): Scene {
  return {
    board: { id: 'board-1', title: 'Board', kind: 'study', revision: 1 },
    layers: [{ id: DEFAULT_LAYER_ID, name: 'Default' }],
    nodes: [
      makeNode('frame-1', 0, 0, { kind: 'frame', width: 600, height: 400 }),
      makeNode('a', 100, 100),
      makeNode('b', 400, 100),
    ],
    connectors: [{
      id: 'link-1', label: 'feeds',
      from: { kind: 'node', nodeId: 'a', side: 'right' },
      to: { kind: 'node', nodeId: 'b', side: 'left' },
    }],
    threads: [],
    retiredNodeIds: [],
    retiredConnectorIds: [],
  }
}

const identity: Camera = { x: 0, y: 0, scale: 1 }

test('hitTest gives a port priority over the node at its anchor', () => {
  const scene = sampleScene()
  expect(hitTest(scene, identity, { x: 200, y: 100 })).toEqual({ type: 'port', nodeId: 'a', side: 'top' })
  expect(hitTest(scene, identity, { x: 300, y: 160 })).toEqual({ type: 'port', nodeId: 'a', side: 'right' })
})

test('hitTest gives a node priority over a frame it overlaps', () => {
  expect(hitTest(sampleScene(), identity, { x: 150, y: 150 })).toEqual({ type: 'node', nodeId: 'a' })
})

test('hitTest returns frames away from nodes and canvas away from everything', () => {
  const scene = sampleScene()
  expect(hitTest(scene, identity, { x: 50, y: 350 })).toEqual({ type: 'frame', nodeId: 'frame-1' })
  expect(hitTest(scene, identity, { x: 1000, y: 1000 })).toEqual({ type: 'canvas' })
})

test('hitTest hits a connector within tolerance and misses it outside tolerance', () => {
  const scene = sampleScene()
  expect(hitTest(scene, identity, { x: 350, y: 165 })).toEqual({ type: 'connector', connectorId: 'link-1' })
  expect(hitTest(scene, identity, { x: 350, y: 190 })).toEqual({ type: 'frame', nodeId: 'frame-1' })
})

test('hit tolerance stays the same number of screen pixels at low zoom', () => {
  const scene = sampleScene()
  const zoomedOut: Camera = { x: 0, y: 0, scale: 0.25 }
  expect(hitTest(scene, identity, { x: 350, y: 180 })).toEqual({ type: 'frame', nodeId: 'frame-1' })
  expect(hitTest(scene, zoomedOut, { x: 87.5, y: 45 })).toEqual({ type: 'connector', connectorId: 'link-1' })
  expect(portAt(scene, identity, { x: 200, y: 120 })).toBeNull()
  expect(portAt(scene, zoomedOut, { x: 50, y: 30 })).toEqual({ nodeId: 'a', side: 'top' })
})

test('portAt returns the nearest port within tolerance and null away from ports', () => {
  const scene = sampleScene()
  expect(portAt(scene, identity, { x: 302, y: 158 })).toEqual({ nodeId: 'a', side: 'right' })
  expect(portAt(scene, identity, { x: 1000, y: 1000 })).toBeNull()
})

test('nodesInRect excludes frames by default and includes them on request', () => {
  const scene = sampleScene()
  const rect = { x: 250, y: 50, width: 400, height: 300 }
  expect(nodesInRect(scene, rect).map(node => node.id)).toEqual(['a', 'b'])
  expect(nodesInRect(scene, rect, { includeFrames: true }).map(node => node.id)).toEqual(['frame-1', 'a', 'b'])
  expect(nodesInRect(scene, { x: 0, y: 0, width: 0, height: 10 })).toEqual([])
})
