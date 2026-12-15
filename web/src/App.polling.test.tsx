// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from './App'

Element.prototype.getAnimations = () => []
Element.prototype.scrollIntoView = () => {}
Element.prototype.checkVisibility = () => true
Element.prototype.getClientRects = () => [] as unknown as DOMRectList
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  Object.defineProperty(document, 'hidden', { configurable: true, value: false })
  window.history.replaceState(null, '', '/')
  vi.stubGlobal('ResizeObserver', ResizeObserverStub)
})

function mockRequests() {
  const status = vi.fn(async () => ({
    ok: true,
    json: async () => ({
      digest: 'impact', processes: {}, checks: {}, diagrams: {}, unmapped: [],
      paths: [], proposals: [], dispositions: {}, stack: {},
    }),
  }))
  const request = vi.fn(async (url: string) => {
    if (url === '/api/session') return { ok: true, json: async () => ({
      token: 'token', head: 'commit', revisions: [],
      manifest: { processes: {}, diagrams: {} },
    }) }
    if (url.startsWith('/api/status')) return status()
    if (url.startsWith('/api/source')) return { ok: true, json: async () => ({
      path: 'docs/protocol.md', kind: 'protocol', source: '# Protocol', hash: 'original',
    }) }
    return { ok: true, json: async () => ({}) }
  })
  vi.stubGlobal('fetch', request)
  return { request, status }
}

test('polls impact only while the impact view is active and visible', async () => {
  window.history.replaceState(null, '', '/?view=design&id=protocol&mode=edit')
  const { status } = mockRequests()
  vi.useFakeTimers()
  render(<App />)
  await act(async () => { await vi.advanceTimersByTimeAsync(0) })
  expect(screen.getByLabelText('Design source')).toBeTruthy()

  status.mockClear()
  await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
  expect(status).not.toHaveBeenCalled()

  await act(async () => { fireEvent.click(screen.getByRole('tab', { name: 'Impact' })) })
  expect(status).toHaveBeenCalledTimes(1)
  status.mockClear()
  await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
  expect(status).toHaveBeenCalled()

  Object.defineProperty(document, 'hidden', { configurable: true, value: true })
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
  status.mockClear()
  await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
  expect(status).not.toHaveBeenCalled()
})
