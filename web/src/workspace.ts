import { useEffect, useRef, useState } from 'react'

export type Actor = { id: string; role: string; verified: boolean }
export type ItemKind = 'note' | 'card' | 'mermaid' | 'frame' | 'link'
export type BoardKind = 'master' | 'study'
export type ReviewSummary = { id: string; title: string; status: string }
export type ReviewItems = ReviewSummary & { item_ids: string[]; blocked: boolean }
export type BoardSummary = {
  id: string; title: string; kind: BoardKind; revision: number
  review_status?: ReviewSummary | null
  approved_review?: (ReviewSummary & { digest: string; board_id: string }) | null
  open_reviews?: ReviewItems[]
}
export type CardFields = { title: string; text: string; x: number; y: number; width: number; height: number; ref: string | null }
export type Card = CardFields & { id: string; kind: ItemKind; versions: Record<keyof CardFields, number> }
export type Link = { id: string; from: string; to: string; label: string }
export type Comment = { id: string; body: string; actor: Actor; created_at: string }
export type Thread = { id: string; item_id: string; resolved: boolean; comments: Comment[] }
export type Board = BoardSummary & { items: Card[]; links: Link[]; threads: Thread[] }
export type ArtifactState = { affected: boolean; review: boolean; repro_status?: string }
export type Session = {
  token: string; actor: Actor; board_mode: 'local' | 'shared'
  manifest: { processes: Record<string, unknown>; diagrams: Record<string, unknown> } | null
  artifact_status?: Record<string, ArtifactState>
}
export type Change = {
  revision: number; actor: Actor; kind: string; created_at: string
  target?: string; fields?: string[]
}
export type Camera = { x: number; y: number; scale: number }
export type Tool = 'select' | 'pan' | 'connect'
export type Inspector = 'item' | 'activity' | 'reviews' | null
export type Operation =
  | { kind: 'item_add'; item: CardFields & { id: string; kind: ItemKind } }
  | { kind: 'item_edit'; item_id: string; patch: Partial<CardFields>; expected: Partial<Card['versions']> }
  | { kind: 'item_remove'; item_id: string; expected_revision: number }
  | { kind: 'link_add'; link: Link }
  | { kind: 'link_remove'; link_id: string }
  | { kind: 'thread_add'; thread_id: string; item_id: string; body: string }
  | { kind: 'thread_reply'; thread_id: string; comment_id: string; body: string }
  | { kind: 'thread_resolve'; thread_id: string; resolved: boolean }
  | { kind: 'board_rename'; title: string; expected_revision: number }
export type Edit = Extract<Operation, { kind: 'item_edit' }>
export type Gesture = { pointer: number; x: number; y: number; scale: number } & (
  | { kind: 'pan'; camera: Camera }
  | { kind: 'move'; items: Card[] }
  | { kind: 'resize'; item: Card }
  | { kind: 'marquee' }
)
export type Pending = { board: string; op_id: string; operation: Operation }
export type QueueEntry = { command: Pending; waiters: ((board: Board | undefined) => void)[] }
export type Failure = { request: Pending; reason: string; current?: Board }
export type Option = { value: string; label: string }

const uid = () => globalThis.crypto.randomUUID()
const message = (error: unknown) => error instanceof Error ? error.message : 'The board request failed.'
export const boardPath = (id: string) => '/api/boards/' + encodeURIComponent(id)
export const expectedFields = (item: Card, patch: Partial<CardFields>) =>
  Object.fromEntries(Object.keys(patch).map(field => [field, item.versions[field as keyof CardFields]]))

export class BoardRequestError extends Error {
  constructor(readonly status: number, readonly payload: { error?: string; current?: Board }) {
    super(payload.error || 'The board request failed.')
  }
}

export async function request<T>(path: string, signal?: AbortSignal, write?: { token: string; body: unknown }): Promise<T> {
  const response = await fetch(path, {
    signal,
    ...(write ? {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Workbench-Token': write.token },
      body: JSON.stringify(write.body),
    } : {}),
  })
  const data = await response.json()
  if (!response.ok) throw new BoardRequestError(response.status, data)
  return data
}

const geometryKeys = ['x', 'y', 'width', 'height']
const isGeometry = (patch: Partial<CardFields>) => Object.keys(patch).every(key => geometryKeys.includes(key))

export function useWorkspace(initialBoard: string | null, surfaceActive = true) {
  const [session, setSession] = useState<Session>()
  const [boards, setBoards] = useState<BoardSummary[]>([])
  const [board, setBoard] = useState<Board>()
  const [boardId, setBoardId] = useState('')
  const [history, setHistory] = useState<Change[]>([])
  const [connection, setConnection] = useState<'loading' | 'ready' | 'offline'>('loading')
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [failure, setFailure] = useState<Failure>()
  const active = useRef('')
  const newest = useRef(-1)
  const writing = useRef(false)
  const queue = useRef<QueueEntry[]>([])
  const requestedBoard = useRef(initialBoard)
  // A board that has just arrived has no camera of its own yet, so the canvas
  // may fit it once. After that the camera belongs to the user.
  const fresh = useRef(true)

  const select = (id: string) => {
    if (!id || active.current === id) return
    flushAllMoves()
    active.current = id
    newest.current = -1
    fresh.current = true
    setBoard(undefined)
    setHistory([])
    setError('')
    setFailure(undefined)
    setBoardId(id)
  }

  const refreshBoards = async (signal?: AbortSignal) => {
    const result = await request<{ boards: BoardSummary[] }>('/api/boards', signal)
    if (signal?.aborted) return
    setBoards(result.boards)
    if (!result.boards.some(item => item.id === active.current)) {
      const requested = requestedBoard.current
      requestedBoard.current = null
      const available = result.boards.find(item => item.id === requested)
      select(available?.id ?? result.boards.find(item => item.kind === 'master')?.id ?? result.boards[0]?.id ?? '')
      if (requested && !available) setError('The linked board is not available in this workspace.')
    }
  }

  const accept = (snapshot: Board) => {
    if (snapshot.id !== active.current || snapshot.revision < newest.current) return
    newest.current = snapshot.revision
    setBoard(snapshot)
    setBoards(current => current.map(item => item.id === snapshot.id
      ? {
        ...item, title: snapshot.title, revision: snapshot.revision,
        open_reviews: 'open_reviews' in snapshot ? snapshot.open_reviews : item.open_reviews,
      }
      : item))
  }

  // The camera is the user's place on the canvas. Only a board that has no
  // place yet may be fitted, and never while the inspector is open.
  const takeFit = () => {
    if (!fresh.current) return false
    fresh.current = false
    return true
  }

  useEffect(() => {
    const controller = new AbortController()
    async function boot() {
      try {
        const details = await request<Session>('/api/session', controller.signal)
        if (controller.signal.aborted) return
        setSession(details)
        void request<{ artifact_status: Session['artifact_status'] }>('/api/artifact-status', controller.signal)
          .then(result => setSession(current => current ? { ...current, artifact_status: result.artifact_status } : current))
          .catch(() => {})
        await refreshBoards(controller.signal)
        if (!controller.signal.aborted) setConnection('ready')
      } catch (caught) {
        if (!controller.signal.aborted) {
          setError(message(caught))
          setConnection('offline')
        }
      }
    }
    void boot()
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!boardId || !surfaceActive) return
    const controller = new AbortController()
    let since = 0
    let initial = true
    setHistory([])
    let timer: number
    let cycles = 0
    async function poll() {
      try {
        const path = boardPath(boardId)
        if (newest.current < 0) accept(await request<Board>(path, controller.signal))
        const feed = await request<{ revision: number; changes: Change[] }>(
          path + '/changes?' + (initial ? 'since=0&tail=160' : 'since=' + since), controller.signal)
        initial = false
        if (controller.signal.aborted) return
        if (feed.revision > newest.current) accept(await request<Board>(path, controller.signal))
        if (controller.signal.aborted) return
        if (feed.changes.length) {
          const changes = feed.changes.filter(change => change.revision > since)
          setHistory(existing => [...existing, ...changes].slice(-160))
          since = Math.max(since, ...changes.map(change => change.revision))
        }
        setConnection('ready')
        if (++cycles % 8 === 0) await refreshBoards(controller.signal)
      } catch (caught) {
        if (!controller.signal.aborted) {
          setConnection('offline')
          if (newest.current < 0) setError(message(caught))
        }
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(poll, session?.board_mode === 'shared' ? 750 : 1800)
      }
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [boardId, session?.board_mode, surfaceActive])

  const run = async (command: Pending): Promise<Board | undefined> => {
    if (!session) return undefined
    setError('')
    setFailure(undefined)
    try {
      const next = await request<Board>(boardPath(command.board) + '/ops', undefined, {
        token: session.token, body: { op_id: command.op_id, ...command.operation },
      })
      accept(next)
      return next
    } catch (caught) {
      if (active.current !== command.board) return undefined
      if (caught instanceof BoardRequestError && caught.status === 409) {
        if (caught.payload.current) accept(caught.payload.current)
        setFailure({ request: command, reason: message(caught), current: caught.payload.current })
      } else if (!(caught instanceof BoardRequestError) || caught.status >= 500) {
        setFailure({ request: command, reason: message(caught) })
      } else {
        setError(message(caught))
      }
      return undefined
    }
  }

  const drain = async () => {
    if (writing.current) return
    const entry = queue.current.shift()
    if (!entry) { setPending(false); return }
    writing.current = true
    setPending(true)
    const result = await run(entry.command)
    entry.waiters.forEach(waiter => waiter(result))
    writing.current = false
    void drain()
  }

  const submit = (command: Pending): Promise<Board | undefined> =>
    new Promise(resolve => {
      queue.current.push({ command, waiters: [resolve] })
      void drain()
    })

  const moves = useRef<Map<string, { board: string; patch: Partial<CardFields>; expected: Partial<Card['versions']>; resolvers: ((board: Board | undefined) => void)[]; timer: number }>>(new Map())

  function flushAllMoves() {
    for (const id of [...moves.current.keys()]) flushMove(id)
  }

  const flushMove = (id: string) => {
    const entry = moves.current.get(id)
    if (!entry) return
    window.clearTimeout(entry.timer)
    moves.current.delete(id)
    void submit({ board: entry.board, op_id: uid(),
      operation: { kind: 'item_edit', item_id: id, patch: entry.patch, expected: entry.expected } })
      .then(result => entry.resolvers.forEach(resolve => resolve(result)))
  }

  const apply = (operation: Operation): Promise<Board | undefined> => {
    if (operation.kind === 'item_edit' && isGeometry(operation.patch)) {
      const id = operation.item_id
      const existing = moves.current.get(id)
      if (existing) {
        window.clearTimeout(existing.timer)
        existing.patch = operation.patch
        existing.expected = operation.expected
        existing.timer = window.setTimeout(() => flushMove(id), 90)
        return new Promise(resolve => existing.resolvers.push(resolve))
      }
      const entry = { board: active.current, patch: operation.patch, expected: operation.expected, resolvers: [] as ((board: Board | undefined) => void)[], timer: 0 }
      const promise = new Promise<Board | undefined>(resolve => entry.resolvers.push(resolve))
      entry.timer = window.setTimeout(() => flushMove(id), 90)
      moves.current.set(id, entry)
      return promise
    }
    for (const id of [...moves.current.keys()]) flushMove(id)
    return submit({ board: active.current, op_id: uid(), operation })
  }

  async function refreshConflict(current: Failure) {
    if (!current.current) return submit(current.request)
    const operation = current.request.operation
    const latest = board ?? current.current
    if (operation.kind === 'item_edit') {
      const item = latest.items.find(candidate => candidate.id === operation.item_id)
      if (!item) return
      return apply({ ...operation, expected: expectedFields(item, operation.patch) })
    }
    if (operation.kind === 'item_remove' || operation.kind === 'board_rename') {
      return apply({ ...operation, expected_revision: latest.revision })
    }
  }

  async function addBoard(title: string, data?: unknown) {
    if (!session) return
    setPending(true)
    setError('')
    try {
      const path = data === undefined ? '/api/boards' : '/api/boards/import'
      const created = await request<Board>(path, undefined, {
        token: session.token, body: data ?? { title, kind: 'study' },
      })
      if (!created.id) throw new Error('The server did not return a board ID.')
      await refreshBoards()
      select(created.id)
      accept(created)
      return created
    } catch (caught) {
      setError(message(caught))
    } finally {
      setPending(false)
    }
  }

  async function boardAction(action: 'layout' | 'populate-pipeline') {
    if (!session || !active.current) return undefined
    setPending(true)
    setError('')
    try {
      const updated = await request<Board>(`${boardPath(active.current)}/${action}`, undefined, {
        token: session.token, body: { op_id: uid() },
      })
      accept(updated)
      return updated
    } catch (caught) {
      setError(message(caught))
      return undefined
    } finally {
      setPending(false)
    }
  }

  return { session, boards, board, boardId, history, connection, error, select, apply, addBoard,
    layoutBoard: () => boardAction('layout'),
    populatePipeline: () => boardAction('populate-pipeline'),
    pending, failure, refreshConflict, resetFailure: () => setFailure(undefined), takeFit }
}
