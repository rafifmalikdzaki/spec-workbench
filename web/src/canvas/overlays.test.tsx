// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { BoardSummary, Camera, Card, ReviewItems, Session, Thread } from '../workspace'
import { NodeOverlays } from './overlays'

vi.mock('../App', () => ({
  Diagram: ({ source }: { source: string }) => <div data-testid="diagram">{source}</div>,
}))

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver

afterEach(() => cleanup())

const versions = { title: 1, text: 1, x: 1, y: 1, width: 1, height: 1, ref: 1 }

function makeItem(patch: Partial<Card> = {}): Card {
  return {
    id: 'n1', kind: 'card', title: 'Alpha', text: 'Body text',
    x: 104, y: 104, width: 235, height: 148, ref: null,
    versions: { ...versions }, ...patch,
  }
}

const camera: Camera = { x: 0, y: 0, scale: 1 }
const session: Session = {
  token: 'token', actor: { id: 'dev', role: 'editor', verified: false }, board_mode: 'local',
  manifest: { processes: { modeling: { path: 'docs/modeling.md' } }, diagrams: {} },
  artifact_status: { modeling: { affected: true, review: false } },
}

function renderOverlays(items: Card[], overrides: {
  selectedIds?: string[]
  session?: Session | undefined
  threads?: Thread[]
  linkedBoardFor?: (item: Card) => BoardSummary | undefined
  reviewsForItem?: (itemId: string) => ReviewItems[]
  viewport?: { width: number; height: number }
} = {}) {
  const callbacks = {
    onOpenItem: vi.fn(),
    onCardKeyDown: vi.fn(),
    onOpenRef: vi.fn(),
    onOpenReview: vi.fn(),
  }
  render(<NodeOverlays
    items={items}
    camera={camera}
    viewport={overrides.viewport ?? { width: 800, height: 600 }}
    selectedIds={overrides.selectedIds ?? []}
    session={overrides.session === undefined ? session : overrides.session}
    threads={overrides.threads ?? []}
    linkedBoardFor={overrides.linkedBoardFor ?? (() => undefined)}
    reviewsForItem={overrides.reviewsForItem ?? (() => [])}
    {...callbacks}
  />)
  return callbacks
}

test('overlays render body, thread count, badges, and the ref link over a pointer-transparent layer', () => {
  const linked: BoardSummary = {
    id: 'study', title: 'Study', kind: 'study', revision: 3,
    review_status: { id: 'r0', title: 'Study review', status: 'approved' },
  }
  const review: ReviewItems = { id: 'r1', title: 'Hold out groups', status: 'open', item_ids: ['n1'], blocked: true }
  const threads: Thread[] = [
    { id: 't1', item_id: 'n1', resolved: false, comments: [] },
    { id: 't2', item_id: 'n1', resolved: false, comments: [] },
    { id: 't3', item_id: 'n1', resolved: true, comments: [] },
  ]
  const callbacks = renderOverlays([makeItem({ ref: 'board:study' })], {
    threads,
    linkedBoardFor: () => linked,
    reviewsForItem: () => [review],
  })
  const article = screen.getByRole('button', { name: 'Select Alpha' }).closest('article')!
  expect(article.style.pointerEvents).toBe('none')
  expect(screen.getByRole('button', { name: 'Select Alpha' }).style.pointerEvents).toBe('auto')
  expect(article.style.left).toBe('104px')
  expect(article.textContent).toContain('Body text')
  expect(screen.getByLabelText('2 open threads').textContent).toBe('2')
  expect(screen.getByText('Approved')).toBeTruthy()
  const badge = screen.getByRole('button', { name: 'Blocked: Hold out groups' })
  expect(badge.style.pointerEvents).toBe('auto')
  fireEvent.click(badge)
  expect(callbacks.onOpenReview).toHaveBeenCalledWith('r1')
  const link = screen.getByRole('button', { name: 'Open board' })
  expect(link.style.pointerEvents).toBe('auto')
  fireEvent.click(link)
  expect(callbacks.onOpenRef).toHaveBeenCalledWith('board:study')
})

test('overlays render mermaid through Diagram and artifact badges, while frames render no body', () => {
  renderOverlays([
    makeItem({ id: 'm1', kind: 'mermaid', title: 'Flow', text: 'flowchart LR', x: 0, y: 0 }),
    makeItem({ id: 'a1', title: 'Model', text: '', ref: 'artifact:modeling', x: 0, y: 200 }),
    makeItem({ id: 'f1', kind: 'frame', title: 'Frame', text: 'Frame body', ref: 'board:study', x: 0, y: 400 }),
  ])
  expect(screen.getByTestId('diagram').textContent).toBe('flowchart LR')
  expect(screen.getByText('Affected')).toBeTruthy()
  const frame = screen.getByRole('button', { name: 'Select Frame' }).closest('article')!
  expect(frame.textContent).not.toContain('Frame body')
  expect(screen.queryByRole('button', { name: 'Open board' })).toBeNull()
})

test('overlays cull off-screen nodes past 120 items but always render the selection', () => {
  const many = Array.from({ length: 140 }, (_, index) =>
    makeItem({ id: `item-${index}`, title: `Card ${index}`, x: index * 260, y: 0 }))
  renderOverlays(many, { selectedIds: ['item-139'] })
  const rendered = document.querySelectorAll('.board-card').length
  expect(rendered).toBeGreaterThan(0)
  expect(rendered).toBeLessThan(140)
  expect(screen.getByRole('button', { name: 'Select Card 139' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Select Card 100' })).toBeNull()
})
