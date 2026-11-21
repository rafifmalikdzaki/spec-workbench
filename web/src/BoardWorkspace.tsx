import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { confirm } from '@ui-sdk/react/alert-dialog'
import { Button } from '@ui-sdk/react/button'
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from '@ui-sdk/react/dialog'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { Input } from '@ui-sdk/react/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
import { Textarea } from '@ui-sdk/react/textarea'
import { OverlayHost } from '@ui-sdk/react/overlays'
import { toast } from '@ui-sdk/react/toast'
import { Diagram } from './App'
import { DesignReviews } from './DesignReviews'
import './board.css'

type Actor = { id: string; role: string; verified: boolean }
type ItemKind = 'note' | 'card' | 'mermaid' | 'frame' | 'link'
type BoardKind = 'master' | 'study'
type ReviewSummary = { id: string; title: string; status: string }
type BoardSummary = {
  id: string; title: string; kind: BoardKind; revision: number
  review_status?: ReviewSummary | null
  approved_review?: (ReviewSummary & { digest: string; board_id: string }) | null
}
type CardFields = { title: string; text: string; x: number; y: number; width: number; height: number; ref: string | null }
type Card = CardFields & { id: string; kind: ItemKind; versions: Record<keyof CardFields, number> }
type Link = { id: string; from: string; to: string; label: string }
type Comment = { id: string; body: string; actor: Actor; created_at: string }
type Thread = { id: string; item_id: string; resolved: boolean; comments: Comment[] }
type Board = BoardSummary & { items: Card[]; links: Link[]; threads: Thread[] }
type Session = {
  token: string; actor: Actor; board_mode: 'local' | 'shared'
  manifest: { processes: Record<string, unknown>; diagrams: Record<string, unknown> } | null
}
type Change = { revision: number; actor: Actor; kind: string; created_at: string }
type Camera = { x: number; y: number; scale: number }
type Tool = 'select' | 'pan' | 'connect'
type Inspector = 'item' | 'activity' | 'reviews' | null
type Operation =
  | { kind: 'item_add'; item: CardFields & { id: string; kind: ItemKind } }
  | { kind: 'item_edit'; item_id: string; patch: Partial<CardFields>; expected: Partial<Card['versions']> }
  | { kind: 'item_remove'; item_id: string; expected_revision: number }
  | { kind: 'link_add'; link: Link }
  | { kind: 'link_remove'; link_id: string }
  | { kind: 'thread_add'; thread_id: string; item_id: string; body: string }
  | { kind: 'thread_reply'; thread_id: string; comment_id: string; body: string }
  | { kind: 'thread_resolve'; thread_id: string; resolved: boolean }
  | { kind: 'board_rename'; title: string; expected_revision: number }
type Edit = Extract<Operation, { kind: 'item_edit' }>
type Gesture = { pointer: number; x: number; y: number; scale: number } & (
  { kind: 'pan'; camera: Camera } | { kind: 'move' | 'resize'; item: Card }
)
type Pending = { board: string; op_id: string; operation: Operation }
type QueueEntry = { command: Pending; waiters: ((board: Board | undefined) => void)[] }
type Failure = { request: Pending; reason: string; current?: Board }
type Option = { value: string; label: string }
const initialCamera = { x: 76, y: 71, scale: 1 }
const uid = () => globalThis.crypto.randomUUID()
const kinds: Record<ItemKind, string> = { card: 'Process', note: 'Note', mermaid: 'Mermaid', frame: 'Frame', link: 'Link' }
const actions: Record<string, string> = {
  item_add: 'Added an item', item_edit: 'Edited an item', item_remove: 'Removed an item',
  link_add: 'Connected items', link_remove: 'Removed a connection', thread_add: 'Started a thread',
  thread_reply: 'Replied to a thread', thread_resolve: 'Updated a thread', board_rename: 'Renamed the board',
}
const eventTime = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const boardPath = (id: string) => '/api/boards/' + encodeURIComponent(id)
const message = (error: unknown) => error instanceof Error ? error.message : 'The board request failed.'
const draftKeys = ['title', 'text', 'ref', 'width', 'height'] as const

type DraftFields = Pick<CardFields, typeof draftKeys[number]>

function readDraft<T>(key: string): T | undefined {
  try {
    const raw = window.sessionStorage.getItem(key)
    return raw ? JSON.parse(raw) as T : undefined
  } catch { return undefined }
}

function writeDraft(key: string, value: unknown | undefined) {
  try {
    if (value === undefined) window.sessionStorage.removeItem(key)
    else window.sessionStorage.setItem(key, JSON.stringify(value))
  } catch { /* A full or blocked store must not break editing. */ }
}

class BoardRequestError extends Error {
  constructor(readonly status: number, readonly payload: { error?: string; current?: Board }) {
    super(payload.error || 'The board request failed.')
  }
}

async function request<T>(path: string, signal?: AbortSignal, write?: { token: string; body: unknown }): Promise<T> {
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

function useWorkspace(initialBoard: string | null) {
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

  const select = (id: string) => {
    if (!id || active.current === id) return
    active.current = id
    newest.current = -1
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
      ? { ...item, title: snapshot.title, revision: snapshot.revision }
      : item))
  }

  useEffect(() => {
    const controller = new AbortController()
    async function boot() {
      try {
        const details = await request<Session>('/api/session', controller.signal)
        if (controller.signal.aborted) return
        setSession(details)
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
    if (!boardId) return
    const controller = new AbortController()
    let since = 0
    let timer: number
    let cycles = 0
    async function poll() {
      try {
        const path = boardPath(boardId)
        if (newest.current < 0) accept(await request<Board>(path, controller.signal))
        const feed = await request<{ revision: number; changes: Change[] }>(path + '/changes?since=' + since, controller.signal)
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
  }, [boardId, session?.board_mode])

  const run = async (command: Pending): Promise<Board | undefined> => {
    if (!session || active.current !== command.board) return undefined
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

  const moves = useRef<Map<string, { patch: Partial<CardFields>; expected: Partial<Card['versions']>; resolvers: ((board: Board | undefined) => void)[]; timer: number }>>(new Map())

  const flushMove = (id: string) => {
    const entry = moves.current.get(id)
    if (!entry) return
    window.clearTimeout(entry.timer)
    moves.current.delete(id)
    void submit({ board: active.current, op_id: uid(),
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
      const entry = { patch: operation.patch, expected: operation.expected, resolvers: [] as ((board: Board | undefined) => void)[], timer: 0 }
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

  return { session, boards, board, boardId, history, connection, error, select, apply, addBoard,
    pending, failure, refreshConflict, resetFailure: () => setFailure(undefined) }
}

function expectedFields(item: Card, patch: Partial<CardFields>) {
  return Object.fromEntries(Object.keys(patch).map(field => [field, item.versions[field as keyof CardFields]]))
}

const geometryKeys = ['x', 'y', 'width', 'height']
const isGeometry = (patch: Partial<CardFields>) => Object.keys(patch).every(key => geometryKeys.includes(key))

function geometry(gesture: Gesture, x: number, y: number) {
  if (gesture.kind === 'pan') return null
  const dx = (x - gesture.x) / gesture.scale
  const dy = (y - gesture.y) / gesture.scale
  return gesture.kind === 'move'
    ? { x: Math.round(gesture.item.x + dx), y: Math.round(gesture.item.y + dy) }
    : { width: Math.max(160, Math.round(gesture.item.width + dx)),
      height: Math.max(104, Math.round(gesture.item.height + dy)) }
}

function zoomAround(camera: Camera, scale: number, x: number, y: number) {
  const nextScale = Math.min(2.5, Math.max(.25, scale))
  const ratio = nextScale / camera.scale
  return { x: x - (x - camera.x) * ratio, y: y - (y - camera.y) * ratio, scale: nextScale }
}

function itemBounds(items: Card[]) {
  return {
    minX: Math.min(...items.map(item => item.x)),
    minY: Math.min(...items.map(item => item.y)),
    maxX: Math.max(...items.map(item => item.x + item.width)),
    maxY: Math.max(...items.map(item => item.y + item.height)),
  }
}

function contentFits(bounds: DOMRect, items: Card[], toolbarHeight: number) {
  const { minX, minY, maxX, maxY } = itemBounds(items)
  return minX >= 24 && minY >= toolbarHeight + 30 && maxX <= bounds.width - 24 && maxY <= bounds.height - 48
}

function fitCamera(bounds: DOMRect, items: Card[], toolbarHeight: number) {
  const { minX, minY, maxX, maxY } = itemBounds(items)
  const top = toolbarHeight + 30
  const bottom = 48
  const scale = Math.max(.25, Math.min(1.5, (bounds.width - 96) / (maxX - minX),
    (bounds.height - top - bottom) / (maxY - minY)))
  return { scale, x: (bounds.width - scale * (minX + maxX)) / 2,
    y: (bounds.height + top - bottom - scale * (minY + maxY)) / 2 }
}

function itemPosition(items: Card[], x: number, y: number, width: number, height: number) {
  const gap = 24
  const objects = items.filter(item => item.kind !== 'frame')
  const candidates = [{ x, y }, ...objects.flatMap(item => [
    { x: item.x - width - gap, y }, { x: item.x + item.width + gap, y },
    { x, y: item.y - height - gap }, { x, y: item.y + item.height + gap },
  ])]
  return candidates.filter(point => objects.every(item => (
    point.x + width + gap <= item.x || item.x + item.width + gap <= point.x ||
    point.y + height + gap <= item.y || item.y + item.height + gap <= point.y
  ))).sort((a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y))[0] ?? { x, y }
}

function Picker({ label, value, options, onChange }: { label: string; value: string; options: Option[]; onChange: (value: string) => void }) {
  return <Field>
    <FieldLabel>{label}</FieldLabel>
    <Select value={value} items={options} onValueChange={value => { if (value !== null) onChange(value) }}>
      <SelectTrigger><SelectValue /></SelectTrigger>
      <SelectContent>{options.map(option => <SelectItem value={option.value} key={option.value}>{option.label}</SelectItem>)}</SelectContent>
    </Select>
  </Field>
}

function NewBoard({ close, save, pending }: { close: () => void; save: (title: string, data?: unknown) => Promise<Board | undefined>; pending: boolean }) {
  const [title, setTitle] = useState('')
  const [importing, setImporting] = useState(false)
  const [json, setJson] = useState('')
  const [error, setError] = useState('')
  return <section className="board-create" aria-label="Create or import a board">
    {importing
      ? <Field><FieldLabel>Board export JSON</FieldLabel><Textarea value={json} onValueChange={setJson} rows={5} /></Field>
      : <Field><FieldLabel>Board title</FieldLabel><Input value={title} onValueChange={setTitle} maxLength={100} /></Field>}
    <div className="board-actions">
      <Button data-primary disabled={pending || !(importing ? json.trim() : title.trim())}
        onClick={async () => {
          setError('')
          let data
          try { if (importing) data = JSON.parse(json) } catch { setError('Enter a valid board export.'); return }
          if (await save(title.trim(), data)) close()
        }}>{importing ? 'Import board' : 'Create board'}</Button>
      <Button onClick={() => setImporting(!importing)}>{importing ? 'Create a blank board' : 'Use a board export'}</Button>
      <Button onClick={close}>Cancel</Button>
    </div>
    {error && <p role="alert" className="board-error">{error}</p>}
  </section>
}

function HelpDialog() {
  return <Dialog>
    <DialogTrigger render={<Button />}>Help</DialogTrigger>
    <DialogContent className="dialog help-dialog">
      <DialogTitle>Working in Spec Workbench</DialogTitle>
      <h3>Sketch a study</h3>
      <p>Add a process, note, Mermaid diagram, frame, or link. Drag a card to move it and drag its bottom-right corner to resize. Use Connect to draw a dependency between two items. Select a card to edit it, discuss it, or remove it.</p>
      <h3>Pin a design for review</h3>
      <p>Open <strong>Design review</strong>, then <strong>New design review</strong>. Name reviewers other than yourself and the decision owner, check the items to pin, and record how the claim gets verified. Reviewers judge each check, block what needs work, and sign off on the pinned snapshot. Board edits after that need a new revision.</p>
      <h3>Keyboard</h3>
      <dl className="help-keys">
        <dt><kbd>+</kbd> <kbd>-</kbd></dt><dd>Zoom in and out</dd>
        <dt><kbd>0</kbd></dt><dd>Fit the board to the window</dd>
        <dt><kbd>Shift</kbd> + wheel</dt><dd>Scroll the board sideways</dd>
        <dt><kbd>Ctrl</kbd> + wheel</dt><dd>Zoom around the pointer; trackpad pinch works too</dd>
        <dt>Arrow keys</dt><dd>Move the selected card 16px, or 48px with Shift</dd>
        <dt><kbd>Esc</kbd></dt><dd>Return to Select and close the details panel</dd>
      </dl>
      <p className="help-more"><a href="https://github.com/rafifmalikdzaki/spec-workbench/blob/main/docs/boards.md" target="_blank" rel="noreferrer">Boards and design reviews reference</a></p>
      <DialogClose render={<Button />}>Close</DialogClose>
    </DialogContent>
  </Dialog>
}

function CardEditor({ item, options, onEdit, unlocked, reset, boardId }: {
  item: Card; options: Option[]; onEdit: (patch: Edit['patch'], expected: Edit['expected']) => Promise<Board | undefined>
  unlocked: boolean; reset: number; boardId: string
}) {
  const draftKey = 'board-draft:' + boardId + ':' + item.id
  const [base, setBase] = useState(item)
  const [draft, setDraft] = useState(item)
  const [recovered, setRecovered] = useState(false)
  const fieldsChanged = draftKeys.filter(key => draft[key] !== base[key])
  const dirty = fieldsChanged.length > 0
  useEffect(() => {
    if (!dirty) { setBase(item); setDraft(item) }
  }, [item, dirty])
  useEffect(() => { setBase(item); setDraft(item) }, [reset])
  useEffect(() => {
    if (!unlocked) return
    const saved = readDraft<DraftFields>(draftKey)
    if (!saved || draftKeys.every(key => saved[key] === item[key])) { writeDraft(draftKey, undefined); return }
    setBase(item)
    setDraft({ ...item, ...saved })
    setRecovered(true)
  }, [draftKey, unlocked])
  useEffect(() => {
    if (!unlocked) return
    writeDraft(draftKey, dirty ? Object.fromEntries(fieldsChanged.map(key => [key, draft[key]])) : undefined)
  }, [draft, dirty, unlocked])
  const patch = Object.fromEntries(fieldsChanged.map(key => [key, draft[key]]))
  return <>
    {recovered && dirty && <p className="board-draft-note" role="status">
      Unsaved edits restored from before the last reload.{' '}
      <Button onClick={() => { writeDraft(draftKey, undefined); setBase(item); setDraft(item); setRecovered(false) }}>Discard edits</Button>
    </p>}
    <Field><FieldLabel>Item title</FieldLabel>
      <Input value={draft.title} readOnly={!unlocked} onValueChange={title => setDraft({ ...draft, title })} maxLength={160} />
    </Field>
    <Field><FieldLabel>{item.kind === 'mermaid' ? 'Mermaid source' : 'Item text'}</FieldLabel>
      <Textarea value={draft.text} readOnly={!unlocked} onValueChange={text => setDraft({ ...draft, text })} rows={item.kind === 'mermaid' ? 6 : 3} />
    </Field>
    {unlocked && <>
      <Picker label="Linked board or artifact" value={draft.ref || ''} options={options}
        onChange={ref => setDraft({ ...draft, ref: ref || null })} />
      <div className="board-size-fields">
        {(['width', 'height'] as const).map(field => <Field key={field}><FieldLabel>{field === 'width' ? 'Width' : 'Height'}</FieldLabel>
          <Input type="number" min={field === 'width' ? 160 : 104} value={String(draft[field])}
            onValueChange={value => setDraft({ ...draft, [field]: Number(value) })} />
        </Field>)}
      </div>
      <Button data-primary disabled={!dirty || !draft.title.trim() || draft.width < 160 || draft.height < 104}
        onClick={async () => {
          const updated = await onEdit(patch, expectedFields(base, patch))
          const saved = updated?.items.find(candidate => candidate.id === item.id)
          if (saved) { setBase(saved); setDraft(saved); writeDraft(draftKey, undefined); setRecovered(false) }
        }}>Save item</Button>
    </>}
    {item.kind === 'mermaid' && draft.text.trim() && <div className="board-mermaid-detail"><Diagram source={draft.text} /></div>}
  </>
}

function ThreadPanel({ itemId, threads, apply, archived = false }: {
  itemId: string; threads: Thread[]; apply: (operation: Operation) => Promise<Board | undefined>; archived?: boolean
}) {
  const [body, setBody] = useState('')
  return <section className="board-threads" aria-label="Item discussion">
    <h3>Discussion</h3>
    {threads.map(thread => <ThreadView key={thread.id} thread={thread} apply={apply} />)}
    {!archived && <>
      <Field><FieldLabel>Comment</FieldLabel><Textarea value={body} onValueChange={setBody} rows={2} /></Field>
      <Button disabled={!body.trim()} onClick={async () => {
        if (await apply({ kind: 'thread_add', thread_id: uid(), item_id: itemId, body: body.trim() })) setBody('')
      }}>Start thread</Button>
    </>}
  </section>
}

function ThreadView({ thread, apply }: { thread: Thread; apply: (operation: Operation) => Promise<Board | undefined> }) {
  const [replying, setReplying] = useState(false)
  const [reply, setReply] = useState('')
  return <article className="board-thread">
    {thread.comments.map(comment => <div key={comment.id} className="board-comment">
      <div><strong>{comment.actor.id}</strong> <small>{eventTime(comment.created_at)}</small></div>
      <p>{comment.body}</p>
    </div>)}
    <div className="board-actions">
      <Button onClick={() => setReplying(!replying)}>{replying ? 'Cancel reply' : 'Reply'}</Button>
      <Button onClick={() => apply({ kind: 'thread_resolve', thread_id: thread.id, resolved: !thread.resolved })}>
        {thread.resolved ? 'Reopen' : 'Resolve'}
      </Button>
    </div>
    {replying && <>
      <Field><FieldLabel>Thread reply</FieldLabel><Textarea value={reply} onValueChange={setReply} rows={2} /></Field>
      <Button disabled={!reply.trim()} onClick={async () => {
        if (await apply({ kind: 'thread_reply', thread_id: thread.id, comment_id: uid(), body: reply.trim() })) {
          setReply('')
          setReplying(false)
        }
      }}>Post reply</Button>
    </>}
  </article>
}

function ConflictNotice({ failure, board, accept, dismiss }: {
  failure: Failure; board: Board | undefined; accept: () => Promise<Board | undefined>; dismiss: () => void
}) {
  const operation = failure.request.operation
  const target = operation.kind === 'item_edit' && board?.items.find(item => item.id === operation.item_id)
  const canRetry = !failure.current || target || operation.kind === 'item_remove' || operation.kind === 'board_rename'
  return <div role="alert" className="board-conflict">
    <strong>{failure.current ? 'The board changed' : 'The edit was not confirmed'}</strong>
    <p>{failure.reason}</p>
    {target && operation.kind === 'item_edit' && <dl>
      {Object.entries(operation.patch).map(([key, draft]) => <div key={key}>
        <dt>{key}</dt><dd>Current: {String(target[key as keyof CardFields] ?? 'None')}</dd>
        <dd>Yours: {String(draft ?? 'None')}</dd>
      </div>)}
    </dl>}
    <div className="board-actions">
      {canRetry && <Button data-primary onClick={accept}>{failure.current ? 'Apply my edit to current version' : 'Retry edit'}</Button>}
      <Button onClick={dismiss}>{failure.current ? 'Keep current board' : 'Dismiss'}</Button>
    </div>
  </div>
}

function BoardConnections({ items, links }: { items: Card[]; links: Link[] }) {
  const marker = useId()
  const anchors = new Map(items.map(item => [item.id, {
    x: item.x + item.width / 2, y: item.y + item.height / 2, width: item.width, height: item.height,
  }]))
  return <svg className="board-wires" aria-hidden="true">
    <defs><marker id={marker} viewBox="0 0 8 8" refX="8" refY="4" markerWidth="6" markerHeight="6" orient="auto">
      <polygon points="0,0 8,4 0,8" />
    </marker></defs>
    {links.map(link => {
      const source = anchors.get(link.from)
      const target = anchors.get(link.to)
      if (!source || !target) return null
      const horizontal = Math.abs(target.x - source.x) > (source.width + target.width) / 2
      const direction = horizontal ? Math.sign(target.x - source.x) : Math.sign(target.y - source.y)
      const x1 = source.x + (horizontal ? direction * source.width / 2 : 0)
      const x2 = target.x - (horizontal ? direction * (target.width / 2 + 3) : 0)
      const y1 = source.y + (horizontal ? 0 : direction * source.height / 2)
      const y2 = target.y - (horizontal ? 0 : direction * (target.height / 2 + 3))
      const x = (x1 + x2) / 2
      const y = (y1 + y2) / 2
      const curve = horizontal ? `C${x},${y1} ${x},${y2}` : `C${x1},${y} ${x2},${y}`
      return <g key={link.id}>
        <path d={`M${x1},${y1} ${curve} ${x2},${y2}`} markerEnd={`url(#${marker})`} />
        {link.label && <text x={x} y={y - 9}>{link.label}</text>}
      </g>
    })}
  </svg>
}

export function BoardWorkspace({ onOpenDesign }: { onOpenDesign: (id?: string) => void }) {
  const [launch] = useState(() => new URLSearchParams(window.location.search))
  const workspace = useWorkspace(launch.get('board'))
  const { session, boards, board, boardId, connection, apply } = workspace
  const followedLaunch = useRef(false)
  const [camera, setCamera] = useState<Camera>(initialCamera)
  const [tool, setTool] = useState<Tool>('select')
  const [inspector, setInspector] = useState<Inspector>(null)
  const [selected, setSelected] = useState('')
  const [connectionStart, setConnectionStart] = useState('')
  const [creating, setCreating] = useState(false)
  const [dragging, setDragging] = useState<{ id: string; patch: Partial<CardFields> }>()
  const [resetEditor, setResetEditor] = useState(0)
  const [rename, setRename] = useState<{ title: string; revision: number }>()
  const [pinnedReview, setPinnedReview] = useState<string>()
  const viewport = useRef<HTMLDivElement>(null)
  const toolbar = useRef<HTMLDivElement>(null)
  const gesture = useRef<Gesture | null>(null)
  const selectedItem = board?.items.find(item => item.id === selected)
  const selectedThreads = board?.threads.filter(thread => thread.item_id === selected) ?? []
  const editing = session?.actor.role === 'admin' || session?.actor.role === 'editor'
  const shownItems = board?.items.map(item => dragging?.id === item.id ? { ...item, ...dragging.patch } : item) ?? []
  const availableBoards = boards.filter(item => item.id !== boardId).map(item => ({ value: 'board:' + item.id, label: item.title }))
  const artifacts = session?.manifest ? ['protocol', ...Object.keys(session.manifest.processes), ...Object.keys(session.manifest.diagrams)] : []
  const availableArtifacts = artifacts.map(id => ({ value: 'artifact:' + id, label: 'Design · ' + id }))
  const approvedReviews = board?.kind === 'master' ? boards.flatMap(item => item.approved_review
    ? [{ value: 'review:' + item.approved_review.id, label: 'Approved · ' + item.title + ' · ' + item.approved_review.title }]
    : []) : []
  const references = [{ value: '', label: 'No link' }, ...availableBoards, ...approvedReviews, ...availableArtifacts]
  if (selectedItem?.ref && !references.some(option => option.value === selectedItem.ref)) {
    references.push({ value: selectedItem.ref, label: selectedItem.ref })
  }

  useEffect(() => {
    setCamera(initialCamera)
    setTool('select')
    setInspector(null)
    setSelected('')
    setConnectionStart('')
    setRename(undefined)
    setPinnedReview(undefined)
  }, [boardId])

  useEffect(() => {
    if (!board || followedLaunch.current) return
    followedLaunch.current = true
    if (launch.get('board') && launch.get('board') !== board.id) return
    const review = launch.get('review')
    const item = launch.get('item')
    if (review) {
      setPinnedReview(review)
      setInspector('reviews')
    } else if (item) {
      setSelected(item)
      setInspector('item')
    }
  }, [board, launch])

  useEffect(() => {
    const target = viewport.current
    if (!target) return
    function wheel(event: WheelEvent) {
      if (!target || event.ctrlKey && event.deltaY === 0) return
      event.preventDefault()
      const rect = target.getBoundingClientRect()
      if (event.shiftKey) {
        setCamera(view => ({ ...view, x: view.x - (event.deltaX || event.deltaY) }))
        return
      }
      setCamera(view => zoomAround(view, view.scale * Math.exp(-event.deltaY * .0015),
        event.clientX - rect.left, event.clientY - rect.top))
    }
    target.addEventListener('wheel', wheel, { passive: false })
    return () => target.removeEventListener('wheel', wheel)
  }, [])

  const chooseTool = (mode: Tool) => { setTool(mode); setConnectionStart('') }

  function openItem(item: Card) {
    if (tool === 'connect' && editing) {
      if (!connectionStart) { setConnectionStart(item.id); return }
      if (connectionStart === item.id) { setConnectionStart(''); return }
      const from = connectionStart
      setConnectionStart('')
      void apply({ kind: 'link_add', link: { id: uid(), from, to: item.id, label: '' } })
      return
    }
    setSelected(item.id)
    setInspector('item')
  }

  async function createItem(kind: ItemKind) {
    if (!board || !editing || !viewport.current) return
    const { width, height } = viewport.current.getBoundingClientRect()
    const itemWidth = kind === 'frame' ? 400 : kind === 'mermaid' ? 320 : 235
    const itemHeight = kind === 'frame' ? 286 : kind === 'mermaid' ? 220 : 148
    const centerX = Math.round((width / 2 - camera.x) / camera.scale - itemWidth / 2)
    const centerY = Math.round((height / 2 - camera.y) / camera.scale - itemHeight / 2)
    const { x, y } = itemPosition(board.items, centerX, centerY, itemWidth, itemHeight)
    let title = kinds[kind]
    for (let index = 2; board.items.some(item => item.title === title); index++) title = `${kinds[kind]} ${index}`
    const item: CardFields & { id: string; kind: ItemKind } = {
      id: uid(), kind, title, ref: null,
      text: kind === 'mermaid' ? 'flowchart LR\n  input[Input] --> result[Result]' : '',
      x, y, width: itemWidth, height: itemHeight,
    }
    if (await apply({ kind: 'item_add', item })) {
      chooseTool('select')
      setSelected(item.id)
      setInspector('item')
      if (x * camera.scale + camera.x < 24 || (x + itemWidth) * camera.scale + camera.x > width - 24 ||
        y * camera.scale + camera.y < 72 || (y + itemHeight) * camera.scale + camera.y > height - 42) {
        setCamera({ ...camera, x: width / 2 - (x + itemWidth / 2) * camera.scale,
          y: height / 2 - (y + itemHeight / 2) * camera.scale })
      }
    }
  }

  function startGesture(event: PointerEvent<HTMLElement>, item?: Card, resizing = false) {
    if (event.button !== 0 && event.button !== 1) return
    const context = { pointer: event.pointerId, x: event.clientX, y: event.clientY, scale: camera.scale }
    if (item) {
      event.stopPropagation()
      if (tool === 'connect') { event.preventDefault(); openItem(item); return }
      if (editing && tool === 'select' && event.button === 0) {
        gesture.current = { ...context, kind: resizing ? 'resize' : 'move', item }
      } else if (tool === 'pan' || event.button === 1) {
        gesture.current = { ...context, kind: 'pan', camera }
      } else {
        openItem(item)
        return
      }
    } else {
      const background = event.target === event.currentTarget || (event.target as HTMLElement).classList.contains('board-world')
      if (!background && event.button !== 1) return
      if (tool === 'connect' && event.button !== 1) { setConnectionStart(''); return }
      gesture.current = { ...context, kind: 'pan', camera }
    }
    try { viewport.current?.setPointerCapture(event.pointerId) } catch { /* A released pointer can finish before capture. */ }
  }

  function moveGesture(event: PointerEvent<HTMLDivElement>) {
    const current = gesture.current
    if (!current || current.pointer !== event.pointerId) return
    if (current.kind === 'pan') {
      setCamera({ ...current.camera, x: current.camera.x + event.clientX - current.x,
        y: current.camera.y + event.clientY - current.y })
    } else {
      const patch = geometry(current, event.clientX, event.clientY)
      if (patch) setDragging({ id: current.item.id, patch })
    }
  }

  function finishGesture(event: PointerEvent<HTMLDivElement>, cancelled = false) {
    const current = gesture.current
    if (!current || current.pointer !== event.pointerId) return
    gesture.current = null
    if (cancelled || current.kind === 'pan') {
      setDragging(undefined)
      return
    }
    if (Math.abs(event.clientX - current.x) + Math.abs(event.clientY - current.y) < 4) {
      setDragging(undefined)
      openItem(current.item)
      return
    }
    const patch = geometry(current, event.clientX, event.clientY)
    if (!patch) return
    const overlay = { id: current.item.id, patch }
    setDragging(overlay)
    void apply({ kind: 'item_edit', item_id: current.item.id, patch,
      expected: expectedFields(current.item, patch) })
      .finally(() => setDragging(previous => previous === overlay ? undefined : previous))
  }

  function moveByKey(event: KeyboardEvent<HTMLElement>, item: Card) {
    const movement: Record<string, number[]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    const direction = movement[event.key]
    if (!direction || !editing) return
    event.preventDefault()
    const step = event.shiftKey ? 48 : 16
    const patch = { x: item.x + step * direction[0], y: item.y + step * direction[1] }
    void apply({ kind: 'item_edit', item_id: item.id, patch, expected: expectedFields(item, patch) })
  }

  function zoom(amount: number) {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds) return
    setCamera(view => zoomAround(view, view.scale * amount, bounds.width / 2, bounds.height / 2))
  }

  function fit() {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds || !board?.items.length) { setCamera(initialCamera); return }
    setCamera(fitCamera(bounds, board.items, toolbar.current?.offsetHeight ?? 44))
  }

  const fittedBoard = useRef('')
  useEffect(() => {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!board?.items.length || !bounds || fittedBoard.current === board.id) return
    fittedBoard.current = board.id
    if (contentFits(bounds, board.items, toolbar.current?.offsetHeight ?? 44)) return
    setCamera(fitCamera(bounds, board.items, toolbar.current?.offsetHeight ?? 44))
  }, [board])

  function openRef(ref: string) {
    if (ref.startsWith('board:')) workspace.select(ref.slice(6))
    if (session?.manifest && ref.startsWith('artifact:')) onOpenDesign(ref.slice(9))
    if (ref.startsWith('review:')) {
      setPinnedReview(ref.slice(7))
      setInspector('reviews')
    }
  }

  function linkLabel(id: string) {
    return board?.items.find(item => item.id === id)?.title ?? id
  }

  return <div className="board-app">
    <header className="board-header">
      <div className="board-identity">
        <span className="board-mark" aria-hidden="true"><i /><i /><i /></span>
        <span>Spec Workbench</span>
      </div>
      <div className="board-heading">
        <h1>{board?.title ?? 'Boards'}</h1>
        {board && editing && <Button onClick={() => setRename({ title: board.title, revision: board.revision })}>Rename</Button>}
      </div>
      <div className="board-header-actions">
        <span className="board-session" title={session?.actor.id}>
          <i data-connection={connection} aria-hidden="true" />{session?.board_mode === 'shared' ? 'Shared' : 'Local'}
        </span>
        {session?.manifest && <Button onClick={() => onOpenDesign()}>Design &amp; Git</Button>}
        <HelpDialog />
      </div>
    </header>
    <div className="board-navigation">
      {boards.length > 0 && <Picker label="Board" value={boardId}
        options={boards.map(choice => ({ value: choice.id, label: choice.title }))} onChange={workspace.select} />}
      {editing && <Button onClick={() => setCreating(!creating)}>New board</Button>}
      <div className="board-review-actions">
        {board && <>
          <Button aria-pressed={inspector === 'activity'} onClick={() => setInspector(inspector === 'activity' ? null : 'activity')}>Activity</Button>
          <Button aria-pressed={inspector === 'reviews'} onClick={() => {
            setPinnedReview(undefined)
            setInspector(inspector === 'reviews' && !pinnedReview ? null : 'reviews')
          }}>Design review</Button>
          <Button render={<a href={boardPath(board.id) + '/export'} download />}>Export board</Button>
        </>}
      </div>
    </div>
    {creating && <NewBoard close={() => setCreating(false)} save={workspace.addBoard} pending={workspace.pending} />}
    {rename !== undefined && board && <form className="board-create" onSubmit={async event => {
      event.preventDefault()
      if (rename.title.trim() && await apply({ kind: 'board_rename', title: rename.title.trim(), expected_revision: rename.revision })) setRename(undefined)
    }}>
      <Field><FieldLabel>Board name</FieldLabel><Input value={rename.title} onValueChange={title => setRename({ ...rename, title })} maxLength={100} /></Field>
      <div className="board-actions"><Button data-primary type="submit" disabled={!rename.title.trim()}>Save name</Button>
        <Button onClick={() => setRename(undefined)}>Cancel</Button></div>
    </form>}
    {workspace.error && <p role="alert" className="board-error">{workspace.error}</p>}
    {workspace.failure && <ConflictNotice failure={workspace.failure} board={board}
      accept={async () => {
        const failure = workspace.failure!
        const result = await workspace.refreshConflict(failure)
        if (result) {
          setResetEditor(value => value + 1)
          if (failure.request.operation.kind === 'board_rename') setRename(undefined)
        }
        return result
      }}
      dismiss={() => {
        if (workspace.failure?.request.operation.kind === 'board_rename') setRename(undefined)
        workspace.resetFailure()
        setResetEditor(value => value + 1)
      }} />}
    <div className="board-space">
      <section className="board-stage" aria-label="Sketch board">
        <div className="board-canvas" ref={viewport} data-tool={tool} onPointerDown={event => startGesture(event)}
          onPointerMove={moveGesture} onPointerUp={event => finishGesture(event)}
          onPointerCancel={event => finishGesture(event, true)} tabIndex={0}
          aria-label="Board canvas" style={{
            backgroundPosition: `${camera.x}px ${camera.y}px`,
            backgroundSize: `${Math.max(6, 23 * camera.scale)}px ${Math.max(6, 23 * camera.scale)}px`,
          }} onKeyDown={event => {
            if (event.key === 'Escape') { chooseTool('select'); setInspector(null) }
            if (event.currentTarget !== event.target) return
            if (event.key === '+' || event.key === '=') { event.preventDefault(); zoom(1.2) }
            if (event.key === '-') { event.preventDefault(); zoom(1 / 1.2) }
            if (event.key === '0') fit()
          }}>
          <div className="board-world" style={{ transform: `translate(${camera.x}px,${camera.y}px) scale(${camera.scale})` }}>
            <BoardConnections items={shownItems} links={board?.links ?? []} />
            {[...shownItems].sort((a, b) => Number(b.kind === 'frame') - Number(a.kind === 'frame')).map(item => {
              const comments = board?.threads.filter(thread => thread.item_id === item.id && !thread.resolved).length ?? 0
              const linked = board?.kind === 'master' && item.ref?.startsWith('board:')
                ? boards.find(candidate => candidate.id === item.ref?.slice(6)) : undefined
              return <article key={item.id} data-kind={item.kind} className="board-card"
                data-selected={selected === item.id} data-from={connectionStart === item.id}
                style={{ left: item.x, top: item.y, width: item.width, height: item.height }}>
                <Button className="board-card-handle" onPointerDown={event => startGesture(event, item)}
                  onKeyDown={event => moveByKey(event, item)} onClick={event => {
                    if (event.detail === 0) openItem(item)
                  }} aria-label={'Select ' + item.title}>
                  <span className="board-card-icon" aria-hidden="true">{item.kind === 'mermaid' ? '◇' : item.kind === 'link' ? '↗' : '◦'}</span>
                  <strong>{item.title}</strong>
                  {comments > 0 && <small aria-label={`${comments} open threads`}>{comments}</small>}
                </Button>
                {item.kind === 'mermaid' && item.text.trim()
                  ? <div className="board-mermaid-card"><Diagram source={item.text} /></div>
                  : item.text && <p>{item.text}</p>}
                {linked?.review_status && <span className="board-review-badge">{linked.review_status.status.replaceAll('_', ' ')}</span>}
                {item.ref?.startsWith('review:') && <span className="board-review-badge">Pinned review</span>}
                {item.ref && <Button className="board-card-link" disabled={item.ref.startsWith('artifact:') && !session?.manifest}
                  onClick={() => openRef(item.ref!)}>{item.ref.startsWith('board:') ? 'Open board' :
                    item.ref.startsWith('review:') ? 'Open pinned review' : 'Open design artifact'}</Button>}
                {editing && tool === 'select' && selected === item.id && <Button className="board-resize"
                  aria-label={'Resize ' + item.title} onPointerDown={event => startGesture(event, item, true)}
                  onClick={() => setInspector('item')}><span aria-hidden="true">⌟</span></Button>}
              </article>
            })}
          </div>
        </div>
        {board && !board.items.length && <div className="board-empty">
          <span className="board-empty-symbol" aria-hidden="true">✣</span>
          <h2>{board.kind === 'master' ? 'Map your studies' : 'Sketch the workflow'}</h2>
          <p>{board.kind === 'master' ? 'Add links to study boards and sketch the dependencies between them.' :
            'Add a process, note, or Mermaid diagram. Connect them as the design takes shape.'}</p>
          {editing && <Button data-primary onClick={() => createItem(board.kind === 'master' ? 'link' : 'card')}>
            {board.kind === 'master' ? 'Add a study link' : 'Add a process'}
          </Button>}
        </div>}
        {!board && <p className="board-empty">{connection === 'offline' ? 'Board unavailable' : 'Loading board…'}</p>}
        {board && <div className="board-tools" ref={toolbar} aria-label="Canvas tools">
          {(['select', 'pan', 'connect'] as Tool[]).map(mode => <Button key={mode} aria-pressed={tool === mode}
            disabled={mode === 'connect' && !editing} onClick={() => chooseTool(mode)}>
            {mode === 'select' ? 'Select' : mode === 'pan' ? 'Pan' : 'Connect'}
          </Button>)}
          {editing && <span className="board-tool-divider" aria-hidden="true" />}
          {editing && (Object.keys(kinds) as ItemKind[]).map(kind => <Button key={kind} onClick={() => createItem(kind)}
            aria-label={'Add ' + kinds[kind].toLowerCase()}>+ {kinds[kind]}</Button>)}
        </div>}
        <div className="board-stage-status">
          <div>{tool === 'connect' ? (connectionStart ? 'Select a destination' : 'Select a starting item') :
            workspace.pending ? 'Saving…' : connection === 'offline' ? 'Reconnecting…' : board ? `Revision ${board.revision}` : ''}
          </div>
          <div className="board-zoom">
            <Button aria-label="Zoom out" onClick={() => zoom(1 / 1.2)}>−</Button>
            <output aria-label="Zoom level">{Math.round(camera.scale * 100)}%</output>
            <Button aria-label="Zoom in" onClick={() => zoom(1.2)}>+</Button>
            <Button onClick={fit}>Fit</Button>
          </div>
        </div>
      </section>
      {inspector && board && <aside className="board-inspector" aria-label="Board details">
        <div className="board-inspector-top">
          <h2>{inspector === 'item' ? (selectedItem ? kinds[selectedItem.kind] : 'Item') :
            inspector === 'activity' ? 'Activity' : 'Design review'}</h2>
          <Button aria-label="Close details" onClick={() => setInspector(null)}>×</Button>
        </div>
        {inspector === 'item' && selectedItem && <>
          <CardEditor key={selectedItem.id} item={selectedItem} options={references} unlocked={editing} reset={resetEditor} boardId={board.id}
            onEdit={(patch, expected) => apply({ kind: 'item_edit', item_id: selectedItem.id, patch, expected })} />
          {board.links.some(link => link.to === selectedItem.id || link.from === selectedItem.id) && <section>
            <h3>Connections</h3>
            {board.links.filter(link => link.to === selectedItem.id || link.from === selectedItem.id).map(link =>
              <div key={link.id} className="board-connection-row">
                <span>{linkLabel(link.from)} → {linkLabel(link.to)}</span>
                {editing && <Button aria-label={`Remove connection from ${linkLabel(link.from)} to ${linkLabel(link.to)}`}
                  onClick={async () => {
                    if (await apply({ kind: 'link_remove', link_id: link.id })) {
                      toast('Connection removed', {
                        action: { label: 'Undo', onAction: () => {
                          void apply({ kind: 'link_add', link: { id: uid(), from: link.from, to: link.to, label: link.label } })
                        } },
                      })
                    }
                  }}>Remove</Button>}
              </div>)}
          </section>}
          <ThreadPanel key={selectedItem.id + '-threads'} itemId={selectedItem.id} threads={selectedThreads} apply={apply} />
          {editing && <Button className="board-danger"
            onClick={async () => {
              const yes = await confirm({
                title: `Remove “${selectedItem.title}”?`,
                description: 'This removes the item and its connections from the board. Its discussion threads stay archived. This cannot be undone.',
                confirmLabel: 'Remove', cancelLabel: 'Cancel',
              })
              if (yes && await apply({ kind: 'item_remove', item_id: selectedItem.id, expected_revision: board.revision })) setInspector(null)
            }}>Remove item</Button>}
        </>}
        {inspector === 'item' && !selectedItem && <>
          <p>The linked item is no longer on the board.</p>
          {selectedThreads.length > 0 && <ThreadPanel key={selected + '-archived'} itemId={selected}
            threads={selectedThreads} apply={apply} archived />}
        </>}
        {inspector === 'activity' && <>
          {workspace.history.length === 0 && <p>No recorded edits yet.</p>}
          <ol className="board-history">{[...workspace.history].reverse().map(change => <li key={change.revision}>
            <strong>{actions[change.kind] ?? change.kind.replaceAll('_', ' ')}</strong>
            <span>{change.actor.id} · {eventTime(change.created_at)}</span>
          </li>)}</ol>
        </>}
        {inspector === 'reviews' && session && <DesignReviews key={pinnedReview ?? board.id}
          boardId={board.id} initialReviewId={pinnedReview} token={session.token} actor={session.actor} />}
      </aside>}
    </div>
    <OverlayHost />
  </div>
}
