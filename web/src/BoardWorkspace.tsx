import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import { confirm } from '@ui-sdk/react/alert-dialog'
import { Button } from '@ui-sdk/react/button'
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from '@ui-sdk/react/dialog'
import { Drawer, DrawerBackdrop, DrawerClose, DrawerContent, DrawerTitle } from '@ui-sdk/react/drawer'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { Input } from '@ui-sdk/react/input'
import { createMenuController, Menu, MenuTrigger } from '@ui-sdk/react/menu'
import { OverlayHost } from '@ui-sdk/react/overlays'
import { SegmentedControl, SegmentedControlIndicator, SegmentedControlItem } from '@ui-sdk/react/segmented-control'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
import { useShortcut } from '@ui-sdk/react/shortcuts'
import { Textarea } from '@ui-sdk/react/textarea'
import { toast } from '@ui-sdk/react/toast'
import type { MenuData } from '@ui-sdk/core/menu'
import { Diagram } from './App'
import { readDraft, writeDraft } from './drafts'
import { DesignReviews } from './DesignReviews'
import { Icon } from './icons'
import { boardPath, expectedFields, useWorkspace } from './workspace'
import type { Board, BoardSummary, Camera, Card, CardFields, Change, Edit, Failure, Gesture, Inspector, ItemKind, Link, Operation, Option, QueueEntry, ReviewItems, Session, Thread, Tool } from './workspace'
import './board.css'

const initialCamera = { x: 76, y: 71, scale: 1 }
const uid = () => globalThis.crypto.randomUUID()
const kinds: Record<ItemKind, string> = { card: 'Process', note: 'Note', mermaid: 'Mermaid', frame: 'Frame', link: 'Link' }
const modes: Record<Tool, string> = { select: 'Select', pan: 'Pan', connect: 'Connect' }
// One Add action for five kinds, so the bar holds one control for creating and
// the menu inside it holds the five. `a` opens it; inside, each item answers its
// own letter (c for Process), shown to the right of its name.
const itemKey = (kind: ItemKind) => kind[0]
const addMenu: MenuData = (Object.entries(kinds) as [ItemKind, string][]).flatMap(([kind, label], index) => [
  ...(index === 4 ? [{ type: 'separator' as const }] : []),
  { value: kind, label: 'Add ' + label.toLowerCase(), shortcut: itemKey(kind) },
])
const actions: Record<string, string> = {
  item_add: 'Added an item', item_edit: 'Edited an item', item_remove: 'Removed an item',
  link_add: 'Connected items', link_remove: 'Removed a connection', thread_add: 'Started a thread',
  thread_reply: 'Replied to a thread', thread_resolve: 'Updated a thread', board_rename: 'Renamed the board',
}

// What changed, not just that something did: the kind, the item it landed on
// and, for an edit, which fields moved. The item may already be gone from the
// board, so an unknown target reads as its id rather than disappearing.
function describeChange(change: Change, board?: Board) {
  const name = change.target ? board?.items.find(item => item.id === change.target)?.title ?? change.target : ''
  if (change.kind === 'item_edit') {
    const fields = (change.fields ?? []).map(field => field === 'ref' ? 'link' : field)
    const what = fields.length === 1 ? `the ${fields[0]}` : 'an item'
    return `Edited ${what}${name ? ': ' + name : ''}`
  }
  const verb = actions[change.kind] ?? change.kind.replaceAll('_', ' ')
  return name && change.kind !== 'board_rename' ? `${verb} · ${name}` : verb
}
const eventTime = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const draftKeys = ['title', 'text', 'ref', 'width', 'height'] as const

type DraftFields = Pick<CardFields, typeof draftKeys[number]>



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
  // On a phone the exact fit shrinks cards below reading size, so the floor is
  // higher there and the user pans the rest.
  const floor = bounds.width < 600 ? .45 : .25
  const scale = Math.max(floor, Math.min(1.5, (bounds.width - 96) / (maxX - minX),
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

function Picker({ label, value, options, onChange, inline = false }: { label: string; value: string; options: Option[]; onChange: (value: string) => void; inline?: boolean }) {
  return <Field>
    {!inline && <FieldLabel>{label}</FieldLabel>}
    <Select value={value} items={options} onValueChange={value => { if (value !== null) onChange(value) }}>
      <SelectTrigger aria-label={inline ? label : undefined}><SelectValue /></SelectTrigger>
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
        <dt><kbd>A</kbd></dt><dd>Open Add to choose an item to add</dd>
        <dt>While Add is open</dt><dd><kbd>C</kbd> adds a process, <kbd>N</kbd> a note, <kbd>M</kbd> a Mermaid diagram, <kbd>F</kbd> a frame, <kbd>L</kbd> a link; Enter adds the highlighted one and <kbd>Esc</kbd> closes Add</dd>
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

function CardBody({ text }: { text: string }) {
  const ref = useRef<HTMLParagraphElement>(null)
  const [clipped, setClipped] = useState(false)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    // The paragraph is the flex child that takes the leftover card height, so
    // scrollHeight can report the full text even while overflow hides it.
    const measure = () => {
      const style = getComputedStyle(node)
      const room = node.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)
      const fits = room > 0 && node.scrollHeight <= room + 1
      // The full text is also the tooltip whenever a fade is drawn or the cut
      // cannot be proven to fit.
      setClipped(!fits)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [text])
  return <p ref={ref} data-clipped={clipped || undefined} title={clipped ? text : undefined}>{text}</p>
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

function useNarrowViewport() {
  const query = '(max-width: 750px)'
  const [narrow, setNarrow] = useState(() => window.matchMedia?.(query).matches ?? false)
  useEffect(() => {
    const list = window.matchMedia?.(query)
    if (!list) return
    const update = () => setNarrow(list.matches)
    update()
    list.addEventListener('change', update)
    return () => list.removeEventListener('change', update)
  }, [])
  return narrow
}

// The history that opened the inspector lives in the board header, so the
// header, the navigation and the stage stay usable while the sheet is modal.
// The list inside the stage is not needed to close the sheet, which is why the
// stage is not listed too.
const sheetBackground = () => ['.board-header', '.board-navigation']
  .flatMap(selector => [...document.querySelectorAll(selector)])

function BoardSheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  // Return focus to whatever opened the sheet; the drawer's own fallback lands
  // on <body> when the opener is inside the element made inert.
  const opener = useRef<HTMLElement | null>(typeof document === 'undefined' ? null : document.activeElement as HTMLElement)
  const restore = () => { const target = opener.current; if (target?.isConnected) requestAnimationFrame(() => target.focus()) }
  return <Drawer open modal side="right" persistentElements={sheetBackground} onOpenChange={open => { if (!open) { onClose(); restore() } }}>
    <DrawerBackdrop className="board-scrim" />
    <DrawerContent className="board-sheet" data-testid="board-sheet" initialFocus="content">
      <div className="board-inspector-top">
        <DrawerTitle render={<h2 />}>{title}</DrawerTitle>
        <DrawerClose render={<Button className="board-sheet-close" />} aria-label="Close details">×</DrawerClose>
      </div>
      {children}
    </DrawerContent>
  </Drawer>
}

// An open sheet keeps the board in view but not in the tab order: `inert`
// takes every list button, the canvas and the tools out of reach while it is
// open, and `aria-busy` tells a screen reader why they are gone.
function inertWhen(condition: boolean) {
  return condition ? { inert: true, 'aria-busy': true } : {}
}

const openRefLabel = (ref: string) =>
  ref.startsWith('board:') ? 'Open board' : ref.startsWith('review:') ? 'Open pinned review' : 'Open design artifact'

const reviewStatusLabel = (status: string) =>
  status === 'open' ? 'In review' : status === 'approved' ? 'Approved' : status.replaceAll('_', ' ')

function refSummary(ref: string, session: Session | undefined, linked?: BoardSummary) {
  if (ref.startsWith('board:')) {
    return linked ? `${linked.kind === 'master' ? 'Master board' : 'Study board'} · revision ${linked.revision}` : 'Linked study board'
  }
  if (ref.startsWith('review:')) return 'Pinned design review'
  if (!ref.startsWith('artifact:') || !session?.manifest) return ''
  const id = ref.slice('artifact:'.length)
  if (id === 'protocol') return 'Research protocol · docs/protocol.md'
  const process = session.manifest.processes[id] as Record<string, unknown> | undefined
  if (process) return typeof process.path === 'string' ? process.path : id
  const diagram = session.manifest.diagrams[id] as Record<string, unknown> | undefined
  if (diagram) return typeof diagram.path === 'string' ? diagram.path : id
  return id
}

export function BoardWorkspace({ onOpenDesign, active = true }: { onOpenDesign: (id?: string) => void; active?: boolean }) {
  const [launch] = useState(() => new URLSearchParams(window.location.search))
  const workspace = useWorkspace(launch.get('board'), active)
  const narrow = useNarrowViewport()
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
  const [add, setAdd] = useState<'menu' | 'sheet' | null>(null)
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
  // The board payload owns every open review; the board list is the fallback
  // for a board switch that has not landed yet.
  const openReviews = ('open_reviews' in (board ?? {}) ? board?.open_reviews : undefined) ??
    boards.find(item => item.id === boardId)?.open_reviews ?? []
  const currentReview = openReviews[0]
  const reviewsByItem = new Map<string, ReviewItems[]>()
  for (const review of openReviews) {
    for (const itemId of review.item_ids) {
      const reviews = reviewsByItem.get(itemId) ?? []
      reviews.push(review)
      reviewsByItem.set(itemId, reviews)
    }
  }
  const reviewsForItem = (itemId: string) => reviewsByItem.get(itemId) ?? []
  function openReviewPanel(reviewId?: string) {
    setPinnedReview(reviewId)
    setInspector('reviews')
  }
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

  // One controller the Menu and its trigger share, so `a` can open the menu
  // they render. A controlled `open` prop fights the menu's own dismissal in
  // this SDK version (Escape and item presses left it open), so it is not used.
  const [addMenuHandle] = useState(() => createMenuController<string>())
  const [addOpen, setAddOpen] = useState(false)

  // Shortcuts stay off while someone types: useShortcut skips inputs by default.
  // `a` opens the menu with its first choice focused. The SDK's manager matches
  // one key at a time, so a registered "a c" never fires; instead the open menu
  // itself answers `c` for Process and so on, while its own buttons keep Enter.
  useShortcut('a', event => {
    event.preventDefault()
    addMenuHandle.open({ focus: 'first', reason: 'shortcut', event })
  }, { description: 'Open Add', when: () => active && !!board && editing })

  // While Add is open, its items answer their own letter, as the menu shows.
  // Capture runs before the menu's typeahead, which would otherwise focus a
  // choice instead of choosing it. Buttons keep Enter, Space and Escape.
  useEffect(() => {
    if (!active) setAddOpen(false)
  }, [active])

  useEffect(() => {
    if (!active || !addOpen || !editing) return
    const press = (event: globalThis.KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.altKey || event.metaKey || event.key.length !== 1) return
      const kind = (Object.keys(kinds) as ItemKind[]).find(key => itemKey(key) === event.key.toLowerCase())
      if (!kind) return
      event.preventDefault()
      event.stopPropagation()
      void createItem(kind)
    }
    window.addEventListener('keydown', press, true)
    return () => window.removeEventListener('keydown', press, true)
  }, [active, addOpen, editing])

  // Opening from a click must not fit: the click lands in the frame that also
  // shows the inspector, so a fit here would hide the card being inspected.
  function openItem(item: Card) {
    if (tool === 'connect' && editing) {
      if (!connectionStart) { setConnectionStart(item.id); return }
      if (connectionStart === item.id) { setConnectionStart(''); return }
      const from = connectionStart
      setConnectionStart('')
      void apply({ kind: 'link_add', link: { id: uid(), from, to: item.id, label: '' } })
      return
    }
    setInspector('item')
    setSelected(item.id)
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
      // A new item is a reframe: it was placed for the whole canvas, so reveal
      // it. The inspector opens over part of that canvas, so measure the stage
      // before opening it and only shift a camera that the cut would hide.
      const safeWidth = viewport.current.getBoundingClientRect().width
      setInspector('item')
      if (x * camera.scale + camera.x < 24 || (x + itemWidth) * camera.scale + camera.x > safeWidth - 24 ||
        y * camera.scale + camera.y < 72 || (y + itemHeight) * camera.scale + camera.y > height - 42) {
        setCamera({ ...camera, x: safeWidth / 2 - (x + itemWidth / 2) * camera.scale,
          y: height / 2 - (y + itemHeight / 2) * camera.scale })
      }
    }
  }

  // Pointer presses open the inspector from the gesture that ends them (see
  // finishGesture), so the click that follows a press must stay inert. Keyboard
  // activation opens here instead: preventDefault consumes the keypress, so the
  // native click never fires and one keypress opens the inspector exactly once.
  function activateByKey(event: KeyboardEvent<HTMLElement>, item: Card) {
    if (event.key !== 'Enter' && event.key !== ' ') {
      moveByKey(event, item)
      return
    }
    if (event.repeat || event.altKey || event.ctrlKey || event.metaKey) return
    event.preventDefault()
    openItem(item)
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
      // A stationary press on a card is a click: select it and open its details.
      // A resize corner only ever resizes, so it never opens anything.
      if (current.kind === 'move') openItem(current.item)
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

  function fit(items = board?.items) {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds || !items?.length) { setCamera(initialCamera); return }
    setCamera(fitCamera(bounds, items, toolbar.current?.offsetHeight ?? 44))
  }

  const fittedBoard = useRef('')
  const inspectorOpen = inspector !== null
  useEffect(() => {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!board?.items.length || !bounds || fittedBoard.current === board.id) return
    if (inspectorOpen || !workspace.takeFit()) return
    fittedBoard.current = board.id
    if (contentFits(bounds, board.items, toolbar.current?.offsetHeight ?? 44)) return
    setCamera(fitCamera(bounds, board.items, toolbar.current?.offsetHeight ?? 44))
  }, [board, inspectorOpen])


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

  function linkedBoardFor(item: Card) {
    return board?.kind === 'master' && item.ref?.startsWith('board:')
      ? boards.find(candidate => candidate.id === item.ref?.slice(6)) : undefined
  }

  const inspectorTitle = inspector === 'item' ? (selectedItem ? kinds[selectedItem.kind] : 'Item') :
    inspector === 'activity' ? 'Activity' : 'Design review'
  const closeInspector = () => setInspector(null)
  // The desktop panel and the narrow sheet render one body: the presentation
  // differs, the content does not.
  const inspectorBody = board ? <>
    {inspector === 'item' && selectedItem && <>
      {selectedItem.ref && (() => {
        const summary = refSummary(selectedItem.ref, session, linkedBoardFor(selectedItem))
        return <div className="board-inspector-ref">
          <div>
            <span>Linked resource</span>
            <strong title={selectedItem.ref}>{summary || selectedItem.ref}</strong>
          </div>
          <Button disabled={selectedItem.ref.startsWith('artifact:') && !session?.manifest}
            onClick={() => openRef(selectedItem.ref!)}>{openRefLabel(selectedItem.ref)}</Button>
        </div>
      })()}
      {selectedItem.kind === 'frame' && <Button onClick={() => fit([selectedItem])}>Fit to frame</Button>}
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
        <strong>{describeChange(change, board)}</strong>
        <span>{change.actor.id} · {eventTime(change.created_at)}</span>
      </li>)}</ol>
    </>}
    {inspector === 'reviews' && session && <DesignReviews key={pinnedReview ?? board.id}
      boardId={board.id} initialReviewId={pinnedReview} token={session.token} actor={session.actor} active={active} />}
  </> : null

  // The board list is another projection of workspace state, not a second store.
  const boardSidebar = <aside className="board-sidebar" aria-label="Board list">
    <div className="sidebar-kicker">Workspace</div>
    {editing && <Button className="board-sidebar-new" aria-label="New board"
      onClick={() => setCreating(true)}><Icon name="plus" size={14} />New board</Button>}
    <section className="sidebar-section">
      <div className="sidebar-heading"><span>Boards</span><small>{boards.length}</small></div>
      <nav className="board-sidebar-nav">
        {boards.map(item => <button type="button" key={item.id} className="sidebar-item"
          aria-label={`Open board ${item.title}`} aria-current={item.id === boardId ? 'page' : undefined}
          onClick={() => workspace.select(item.id)}>
          <span className="sidebar-icon" aria-hidden="true"><Icon name={item.kind === 'master' ? 'boards' : 'folder'} size={15} /></span>
          <span className="sidebar-item-label">{item.title}</span>
          {item.review_status?.status === 'open' && <i className="sidebar-dot" aria-hidden="true" />}
          <small className="board-sidebar-revision" title={`Revision ${item.revision}`}>{item.revision}</small>
        </button>)}
      </nav>
    </section>
    <div className="sidebar-foot">SQLite · {session?.board_mode === 'shared' ? 'Shared' : 'Local'} workspace</div>
  </aside>

  return <div className="board-app">
    <header className="board-header">
      <div className="board-identity">
        <span className="board-crumb-icon" aria-hidden="true"><Icon name="boards" size={16} /></span>
        <span className="board-product">Spec Workbench</span>
        <span className="board-crumb-sep" aria-hidden="true">/</span>
        <div className="board-heading">
          <h1>{board?.title ?? boards.find(item => item.id === boardId)?.title ?? 'Boards'}</h1>
        </div>
      </div>
      <div className="board-header-actions">
        <span className="board-session" title={session?.actor.id}>
          <i data-connection={connection} aria-hidden="true" />{session?.board_mode === 'shared' ? 'Shared' : 'Local'}
        </span>
        {board && editing && <Button onClick={() => setRename({ title: board.title, revision: board.revision })}>Rename</Button>}
        {session?.manifest && <Button onClick={() => onOpenDesign()}><Icon name="design" size={15} />Design &amp; Git</Button>}
        <HelpDialog />
      </div>
    </header>
    <div className="board-frame">
      {boardSidebar}
      <div className="board-main">
    <div className="board-navigation">
      <div className="board-view-label">
        <span>{board?.kind === 'master' ? 'Study map' : 'Study board'}</span>
        {board && <small>{board.items.length} {board.items.length === 1 ? 'item' : 'items'} · Revision {board.revision}</small>}
      </div>
      <div className="board-navigation-main">
        {boards.length > 0 && <Picker inline label="Board" value={boardId}
          options={boards.map(choice => ({ value: choice.id, label: choice.title }))} onChange={workspace.select} />}
      </div>
      <div className="board-review-actions">
        {board && <>
          {currentReview && <Button className="board-review-current"
            aria-pressed={inspector === 'reviews' && (openReviews.length === 1 ? pinnedReview === currentReview.id : !pinnedReview)}
            onClick={() => inspector === 'reviews' && (openReviews.length === 1 ? pinnedReview === currentReview.id : !pinnedReview)
              ? setInspector(null) : openReviewPanel(openReviews.length === 1 ? currentReview.id : undefined)}>
            {openReviews.length === 1 ? `${currentReview.title} · ${currentReview.status.replaceAll('_', ' ')}` : `${openReviews.length} open reviews`}
          </Button>}
          <Button aria-pressed={inspector === 'activity'} onClick={() => setInspector(inspector === 'activity' ? null : 'activity')}>
            <Icon name="activity" size={15} />Activity
          </Button>
          <Button aria-pressed={inspector === 'reviews'} onClick={() => {
            setPinnedReview(undefined)
            setInspector(inspector === 'reviews' && !pinnedReview ? null : 'reviews')
          }}><Icon name="review" size={15} />Design review</Button>
          <Button render={<a href={boardPath(board.id) + '/export'} download />}>
            <Icon name="export" size={15} />Export board
          </Button>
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
    <main className="board-space">
      <section className="board-stage" aria-label="Sketch board" {...inertWhen(narrow && inspectorOpen)}>
        <div className="board-canvas" ref={viewport} data-tool={tool} hidden={narrow} onPointerDown={event => startGesture(event)}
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
              const linked = linkedBoardFor(item)
              const summary = item.ref ? refSummary(item.ref, session, linked) : ''
              const itemReviews = reviewsForItem(item.id)
              const blockedReview = itemReviews.find(review => review.blocked)
              const badgeReview = blockedReview ?? itemReviews[0]
              const itemReviewLabel = blockedReview ? 'Blocked' : itemReviews.length ? 'In review' : ''
              return <article key={item.id} data-kind={item.kind} className="board-card"
                data-selected={selected === item.id} data-from={connectionStart === item.id}
                style={{ left: item.x, top: item.y, width: item.width, height: item.height }}>
                <Button className="board-card-handle" onPointerDown={event => startGesture(event, item)}
                  onKeyDown={event => activateByKey(event, item)} onClick={event => {
                    if (event.detail === 0) openItem(item)
                  }}
                  aria-label={'Select ' + item.title}>
                  <span className="board-card-icon" aria-hidden="true">{item.kind === 'mermaid' ? '◇' : item.kind === 'link' ? '↗' : '◦'}</span>
                  <strong>{item.title}</strong>
                  {comments > 0 && <small aria-label={`${comments} open threads`}>{comments}</small>}
                </Button>
                {item.kind === 'mermaid' && item.text.trim()
                  ? <div className="board-mermaid-card"><Diagram source={item.text} /></div>
                  : item.text && <CardBody text={item.text} />}
                {!item.text && summary && <span className="board-card-meta" title={summary}>{summary}</span>}
                {(() => {
                  const st = item.ref?.startsWith('artifact:') ? session?.artifact_status?.[item.ref.slice(9)] : undefined
                  const artifactChip = itemReviews.length === 0 && st
                    ? (st.review ? 'Review needed' : st.affected ? 'Affected' : st.repro_status === 'passed' ? 'Verified' : '')
                    : ''
                  const hasBadges = !!(linked?.review_status || item.ref?.startsWith('review:') || itemReviews.length || artifactChip)
                  if (!hasBadges) return null
                  return <div className="board-card-badges">
                    {linked?.review_status && <span className="board-review-badge">{reviewStatusLabel(linked.review_status.status)}</span>}
                    {item.ref?.startsWith('review:') && <span className="board-review-badge">Pinned review</span>}
                    {itemReviews.length > 0 && <Button className="board-review-badge" data-blocked={blockedReview ? true : undefined}
                      aria-label={`${itemReviewLabel}: ${badgeReview.title}`}
                      onClick={() => openReviewPanel(itemReviews.length === 1 ? itemReviews[0].id : undefined)}>{itemReviewLabel}</Button>}
                    {artifactChip && <span className="board-review-badge" data-artifact-state={artifactChip.toLowerCase().replace(' ', '-')}>{artifactChip}</span>}
                  </div>
                })()}
                {item.ref && <Button className="board-card-link" disabled={item.ref.startsWith('artifact:') && !session?.manifest}
                  onClick={() => openRef(item.ref!)}>{openRefLabel(item.ref)}</Button>}
                {editing && tool === 'select' && selected === item.id && <Button className="board-resize"
                  aria-label={'Resize ' + item.title} onPointerDown={event => startGesture(event, item, true)}>
                  <span aria-hidden="true">⌟</span></Button>}
              </article>
            })}
          </div>
        </div>
        {board && !board.items.length && <div className="board-empty">
          <span className="board-empty-symbol" aria-hidden="true">✣</span>
          <h2>{board.kind === 'master' ? 'Map your studies' : 'Sketch the workflow'}</h2>
          <p>{board.kind === 'master' ? 'Add links to study boards and sketch the dependencies between them.' :
            'Add a process, note, or Mermaid diagram. Connect them as the design takes shape.'}</p>
          {editing && <div className="board-actions" style={{ justifyContent: 'center' }}>
            <Button data-primary onClick={() => createItem(board.kind === 'master' ? 'link' : 'card')}>
              {board.kind === 'master' ? 'Add a study link' : 'Add a process'}
            </Button>
            {board.kind === 'study' && session?.manifest && (
              <Button onClick={() => { void workspace.populatePipeline().then(res => { if (res) fit(res.items) }) }}>
                Import pipeline
              </Button>
            )}
          </div>}
        </div>}
        {!board && <p className="board-empty">{connection === 'offline' ? 'Board unavailable' : 'Loading board…'}</p>}
        {board && board.items.length > 0 && narrow && <ul className="board-list" aria-label="Board items" {...inertWhen(inspectorOpen)}>
          {board.items.filter(item => item.kind !== 'frame').map(item => {
            const linked = linkedBoardFor(item)
            const summary = item.ref ? refSummary(item.ref, session, linked) : ''
            const itemReviews = reviewsForItem(item.id)
            const blockedReview = itemReviews.find(review => review.blocked)
            const badgeReview = blockedReview ?? itemReviews[0]
            const itemReviewLabel = blockedReview ? 'Blocked' : itemReviews.length ? 'In review' : ''
            const st = item.ref?.startsWith('artifact:') ? session?.artifact_status?.[item.ref.slice(9)] : undefined
            const chip = linked?.review_status ? reviewStatusLabel(linked.review_status.status)
              : itemReviews.length === 0 && st
                ? (st.review ? 'Review needed' : st.affected ? 'Affected' : st.repro_status === 'passed' ? 'Verified' : '')
                : ''
            return <li key={item.id}>
              <button onClick={() => openItem(item)} data-selected={selected === item.id}>
                <strong>{item.title}</strong>
                {summary && <span className="board-list-meta">{summary}</span>}
                {item.kind === 'mermaid' && item.text.trim()
                  ? <span className="board-list-diagram"><Diagram source={item.text} /></span>
                  : item.text && <span>{item.text}</span>}
                {chip && <span className="board-review-badge" data-artifact-state={chip.toLowerCase().replace(' ', '-')}>{chip}</span>}
              </button>
              {/* The badge is a sibling of the row, not a nested control: a press
                  has to open the review, never the item the row opens. */}
              {itemReviews.length > 0 && <div className="board-list-review">
                <Button className="board-review-badge" data-blocked={blockedReview ? true : undefined}
                  aria-label={`${itemReviewLabel}: ${badgeReview.title}`}
                  onClick={() => openReviewPanel(itemReviews.length === 1 ? itemReviews[0].id : undefined)}>{itemReviewLabel}</Button>
              </div>}
            </li>
          })}
        </ul>}
        {board && <div className="board-toolbar" ref={toolbar}>
          <div className="board-tools" aria-label="Canvas tools">
            <SegmentedControl aria-label="Canvas mode" value={tool} onValueChange={value => chooseTool(value as Tool)}>
              <SegmentedControlIndicator />
              {(Object.keys(modes) as Tool[]).map(mode => <SegmentedControlItem key={mode} value={mode}
                disabled={mode === 'connect' && !editing}>{modes[mode]}</SegmentedControlItem>)}
            </SegmentedControl>
          </div>
          {/* The create action sits beside the modes, not inside their bar:
              its menu opens downward from here, and its height cannot grow
              the row. */}
          {editing && <div className="board-add">
            <Menu items={addMenu} controller={addMenuHandle} onOpenChange={open => setAddOpen(open)}
              onAction={value => { void createItem(value as ItemKind) }}>
              <MenuTrigger controller={addMenuHandle} aria-label="Add item" aria-keyshortcuts="A" className="board-add-trigger">+ Add</MenuTrigger>
            </Menu>
          </div>}
        </div>}
        <div className="board-stage-status">
          <div>{tool === 'connect' ? (connectionStart ? 'Select a destination' : 'Select a starting item') :
            workspace.pending ? 'Saving…' : connection === 'offline' ? 'Reconnecting…' : board ? `Revision ${board.revision}` : ''}
          </div>
          {/* The canvas bar is hidden once the cards read as a list, so the
              phone reaches the same Add choices from a sheet. */}
          {board && editing && <Button data-primary className="board-add-sheet-trigger" onClick={() => setAdd('sheet')}>+ Add</Button>}
          <div className="board-zoom">
            <Button aria-label="Zoom out" onClick={() => zoom(1 / 1.2)}>−</Button>
            <output aria-label="Zoom level">{Math.round(camera.scale * 100)}%</output>
            <Button aria-label="Zoom in" onClick={() => zoom(1.2)}>+</Button>
            <Button onClick={() => fit()}>Fit</Button>
            {editing && (board?.items.length ?? 0) > 1 && (
              <Button onClick={() => { void workspace.layoutBoard().then(res => { if (res) fit(res.items) }) }}>Tidy</Button>
            )}
          </div>
        </div>
        {board && editing && <Drawer open={add === 'sheet'} onOpenChange={open => setAdd(open ? 'sheet' : null)}>
          <DrawerContent className="board-add-sheet relative">
            <DrawerTitle>Add an item</DrawerTitle>
            {(Object.keys(kinds) as ItemKind[]).map(kind => <Button key={kind} onClick={() => {
              setAdd(null)
              void createItem(kind)
            }}>{kinds[kind]}</Button>)}
            <DrawerClose render={<Button />}>Cancel</DrawerClose>
          </DrawerContent>
        </Drawer>}
      </section>
      {inspector && board && narrow && <BoardSheet title={inspectorTitle} onClose={closeInspector}>
        {inspectorBody}
      </BoardSheet>}
      {inspector && board && !narrow && <aside className="board-inspector" aria-label="Board details">
        <div className="board-inspector-top">
          <h2>{inspectorTitle}</h2>
          <Button aria-label="Close details" onClick={() => setInspector(null)}>×</Button>
        </div>
        {inspectorBody}
      </aside>}
    </main>
      </div>
    </div>
    <OverlayHost />
  </div>
}
