// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Camera, Card, Link } from '../workspace'
import { Minimap } from './Minimap'

const originalRect = Element.prototype.getBoundingClientRect

beforeEach(() => {
  Element.prototype.getBoundingClientRect = function () {
    return {
      x: 0, y: 0, left: 0, top: 0, right: 164, bottom: 108,
      width: 164, height: 108, toJSON() { return this },
    } as DOMRect
  }
})

afterEach(() => {
  cleanup()
  Element.prototype.getBoundingClientRect = originalRect
})

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }
const item: Card = {
  id: 'n1', kind: 'card', title: 'Alpha', text: '', x: 0, y: 0, width: 100, height: 100,
  ref: null, versions: { ...versions },
}
const second: Card = { ...item, id: 'n2', title: 'Beta', x: 300 }
const links: Link[] = [{ id: 'l1', from: 'n1', to: 'n2', label: '' }]
const camera: Camera = { x: 0, y: 0, scale: 1 }

test('minimap draws items, links, and the viewport rect', () => {
  render(<Minimap items={[item, second]} links={links} camera={camera}
    viewport={{ width: 800, height: 600 }} selectedIds={['n2']} onNavigate={() => {}} />)
  expect(screen.getByRole('button', { name: /Board minimap/ })).toBeTruthy()
  expect(document.querySelectorAll('.board-minimap-item')).toHaveLength(2)
  expect(document.querySelector('.board-minimap-item[data-selected="true"]')).toBeTruthy()
  expect(document.querySelectorAll('.board-minimap-link')).toHaveLength(1)
  expect(document.querySelector('.board-minimap-viewport')).toBeTruthy()
})

test('minimap pointer press navigates to the pressed world point', () => {
  const onNavigate = vi.fn()
  render(<Minimap items={[item, second]} links={links} camera={camera}
    viewport={{ width: 800, height: 600 }} selectedIds={[]} onNavigate={onNavigate} />)
  fireEvent.pointerDown(screen.getByRole('button', { name: /Board minimap/ }), {
    button: 0, pointerId: 1, clientX: 82, clientY: 54,
  })
  expect(onNavigate).toHaveBeenCalledTimes(1)
  const point = onNavigate.mock.calls[0][0] as { x: number; y: number }
  expect(Number.isFinite(point.x)).toBe(true)
  expect(Number.isFinite(point.y)).toBe(true)
})

test('minimap renders nothing without items or a measured viewport', () => {
  const { container, rerender } = render(<Minimap items={[]} links={[]} camera={camera}
    viewport={{ width: 800, height: 600 }} selectedIds={[]} onNavigate={() => {}} />)
  expect(container.firstChild).toBeNull()
  rerender(<Minimap items={[item]} links={[]} camera={camera}
    viewport={{ width: 0, height: 0 }} selectedIds={[]} onNavigate={() => {}} />)
  expect(container.firstChild).toBeNull()
})
