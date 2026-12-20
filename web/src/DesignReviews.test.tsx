// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createAgent } from '@ui-sdk/react/agent'
import { overlays } from '@ui-sdk/core/overlays'
import { OverlayHost } from '@ui-sdk/react/overlays'
import { afterEach, expect, test, vi } from 'vitest'
import { DesignReviews } from './DesignReviews'

HTMLElement.prototype.showPopover = function () {}
HTMLElement.prototype.hidePopover = function () {}
document.head.append(Object.assign(document.createElement('style'), {
  textContent: '[popover] { display: block !important }',
}))
Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
// ui-sdk's toast region measures itself; jsdom ships no ResizeObserver.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver
const agent = createAgent()
afterEach(() => { cleanup(); vi.unstubAllGlobals()
  for (const entry of overlays.entries()) overlays.unmount(entry.id) })

const reviewer = { id: 'reviewer', role: 'member', verified: true }
const author = { id: 'author', role: 'editor', verified: true }
const check = { id: 'objective', label: 'Clear objective' }
const review = {
  id: 'pinned-review', digest: 'pinned-digest', status: 'open', revision: 3,
  snapshot: {
    board: {
      id: 'study', title: 'Calibration', revision: 7,
      items: [{ id: 'hypothesis', kind: 'note', title: 'Hypothesis', text: 'Pinned wording' }],
      references: {},
    },
    title: 'Verify study design', author, objective: 'Detect calibration drift', rationale: '',
    results: 'Validate on day two', owner: author.id, reviewers: [reviewer.id], checklist: [check],
    review_kind: 'design', evidence: [], predecessor: null,
  },
  comments: [], judgments: [{ check_id: check.id, passed: true, reason: '', actor: reviewer }],
  blockers: [], approvals: [], events: [],
}

function mockRequests() {
  const fetch = vi.fn(async (input: string, options?: RequestInit) => {
    let data: object = review
    if (input === '/api/boards/master/reviews') data = { reviews: [] }
    if (input === '/api/boards/study') data = review.snapshot.board
    if (input === '/api/boards/study/reviews' && options?.method === 'GET') data = { reviews: [] }
    if (input === '/api/reviews/pinned-review/ops') data = {
      ...review, revision: 4, status: 'approved', approvals: [
        { actor: reviewer, digest: review.digest, at: '2026-11-21T12:00:00Z' },
      ],
    }
    return { ok: true, json: async () => data }
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('opens a pinned review from the Masterboard and approves its exact digest after confirming', async () => {
  const fetch = mockRequests()
  render(<><DesignReviews boardId="master" token="token" actor={reviewer} initialReviewId={review.id} /><OverlayHost /></>)
  expect(await screen.findByText('Verify study design')).toBeTruthy()
  expect(screen.getByText('Calibration · revision 7')).toBeTruthy()
  expect(screen.getByText('In review')).toBeTruthy()
  expect(screen.getByText(/Your turn: approve the pinned snapshot/)).toBeTruthy()
  expect(agent.snapshot().filter(entry => !entry.offPage).some(entry => entry.label === 'Approve pinned review')).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: 'Approve pinned review' }))
  const dialog = await screen.findByRole('alertdialog')
  expect(dialog.textContent).toContain('pinned-digest')
  fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(await screen.findByText('reviewer · Verified account')).toBeTruthy()
  const call = fetch.mock.calls.find(([path]) => path === '/api/reviews/pinned-review/ops')
  expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({
    op_id: expect.any(String), kind: 'approve', digest: 'pinned-digest',
  })
})

test('shows the author their role and who acts next instead of judge controls', async () => {
  mockRequests()
  render(<><DesignReviews boardId="master" token="token" actor={author} initialReviewId={review.id} /><OverlayHost /></>)
  expect(await screen.findByText('Verify study design')).toBeTruthy()
  expect(screen.getByText(/You opened this review/)).toBeTruthy()
  expect(screen.getByText(/Every check passes/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Approve pinned review' })).toBeNull()
  expect(screen.getByText('reviewer passed')).toBeTruthy()
})

test('names the owner as the next actor while a blocker awaits a response', async () => {
  const blocked = { ...review, blockers: [{
    id: 'b1', check_id: check.id, body: 'Group key unclear', actor: reviewer,
    at: '2026-11-21T12:00:00Z', response: null, resolution: null,
  }] }
  const fetch = vi.fn(async (input: string) => ({ ok: true, json: async () =>
    input === '/api/reviews/pinned-review' ? blocked : { reviews: [] } }))
  vi.stubGlobal('fetch', fetch)
  render(<><DesignReviews boardId="master" token="token" actor={reviewer} initialReviewId={review.id} /><OverlayHost /></>)
  expect(await screen.findByText(/Waiting on author \(decision owner\) to respond/)).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Approve pinned review' }).hasAttribute('disabled')).toBe(true)
})

test('refuses to pin a review that names the author as its own reviewer', async () => {
  mockRequests()
  render(<DesignReviews boardId="study" token="token" actor={author} />)
  fireEvent.click(screen.getByRole('button', { name: 'New design review' }))
  expect(screen.queryByRole('alert')).toBeNull()
  fireEvent.input(await screen.findByLabelText('Review title'), { target: { value: 'Self review' } })
  fireEvent.input(screen.getByLabelText('Objective'), { target: { value: 'Objective' } })
  fireEvent.input(screen.getByLabelText('Reviewer IDs'), { target: { value: 'author' } })
  fireEvent.click(screen.getByRole('checkbox', { name: 'Hypothesis' }))
  expect(screen.getByText(/You authored this review/)).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Pin and open review' }).hasAttribute('disabled')).toBe(true)
  fireEvent.input(screen.getByLabelText('Reviewer IDs'), { target: { value: 'reviewer' } })
  expect(screen.getByRole('button', { name: 'Pin and open review' }).hasAttribute('disabled')).toBe(false)
})

test('opens a review with the selected board item and loaded revision', async () => {
  const fetch = mockRequests()
  render(<DesignReviews boardId="study" token="token" actor={author} />)
  fireEvent.click(screen.getByRole('button', { name: 'New design review' }))
  const title = await screen.findByLabelText('Review title')
  fireEvent.input(title, { target: { value: 'Review hypothesis' } })
  fireEvent.input(screen.getByLabelText('Objective'), { target: { value: 'Explain fit behavior' } })
  fireEvent.input(screen.getByLabelText('Reviewer IDs'), { target: { value: 'reviewer' } })
  fireEvent.input(screen.getByLabelText('Verification plan'), { target: { value: 'Check retained data' } })
  fireEvent.click(screen.getByRole('checkbox', { name: 'Hypothesis' }))
  fireEvent.click(screen.getByRole('button', { name: 'Pin and open review' }))
  expect(await screen.findByRole('heading', { name: 'Verify study design' })).toBeTruthy()
  const call = fetch.mock.calls.find(([path, options]) => path === '/api/boards/study/reviews' && options?.method === 'POST')
  expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({
    title: 'Review hypothesis', item_ids: ['hypothesis'], expected_revision: 7,
    reviewers: ['reviewer'], op_id: expect.any(String),
  })
})
