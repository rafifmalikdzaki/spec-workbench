// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { useWorkspace, type Board } from './workspace'

const item = {
  id: 'shared-item', kind: 'card' as const, title: 'Card', text: '', ref: null,
  x: 0, y: 0, width: 260, height: 160,
  versions: { title: 0, text: 0, ref: 0, x: 0, y: 0, width: 0, height: 0 },
}

const board = (id: string): Board => ({
  id, title: id, kind: 'study', revision: 0, items: [item], links: [], threads: [],
})

const response = (value: unknown) => ({ ok: true, json: async () => value })

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('queued geometry edits stay on their source board after a board switch', async () => {
  const request = vi.fn(async (url: string, options?: RequestInit) => {
    if (url === '/api/session') return response({
      token: 'token', actor: { id: 'author', role: 'admin', verified: false },
      board_mode: 'local', manifest: null,
    })
    if (url === '/api/boards') return response({ boards: [
      { id: 'board-a', title: 'A', kind: 'study', revision: 0 },
      { id: 'board-b', title: 'B', kind: 'study', revision: 0 },
    ] })
    if (url.startsWith('/api/boards/board-a/changes')) return response({ revision: 0, changes: [] })
    if (url.startsWith('/api/boards/board-b/changes')) return response({ revision: 0, changes: [] })
    if (url === '/api/boards/board-a') return response(board('board-a'))
    if (url === '/api/boards/board-b') return response(board('board-b'))
    if (url === '/api/boards/board-a/ops') return response(board('board-a'))
    if (url === '/api/boards/board-b/ops') return response(board('board-b'))
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.stubGlobal('fetch', request)

  const { result } = renderHook(() => useWorkspace(null))
  await waitFor(() => expect(result.current.boardId).toBe('board-a'))

  vi.useFakeTimers()
  let pending: Promise<Board | undefined>
  act(() => {
    pending = result.current.apply({
      kind: 'item_edit', item_id: item.id, patch: { x: 40 }, expected: { x: 0 },
    })
  })
  act(() => result.current.select('board-b'))
  await act(async () => { await vi.advanceTimersByTimeAsync(100) })
  await pending!

  const writes = request.mock.calls.filter(([, options]) => options?.method === 'POST')
  expect(writes.map(([url]) => url)).toEqual(['/api/boards/board-a/ops'])
})
