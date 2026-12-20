import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode, type RefObject } from 'react'
import { confirm } from '@ui-sdk/react/alert-dialog'
import { Button } from '@ui-sdk/react/button'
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
import { BoardConnections } from './BoardConnections'
import { BoardFind } from './BoardFind'
import { BoardMinimap } from './BoardMinimap'
import { BoardSidebar } from './BoardSidebar'
import { HelpDialog, NewBoard } from './BoardDialogs'
import { Mosaic } from './Mosaic'
import { artifactStatusChip, openRefLabel, refSummary, reviewStatusLabel } from './boardMeta'
import {
  clampScale, contentFits, DOT_STEP, fitCamera, itemPosition, marqueeRect, panBy, resizePatch, screenToWorld,
  selectInMarquee, snapMoveDelta, SpatialGrid, viewportWorldRect, zoomAround, type Point,
} from './boardEngine'
import { Icon } from './icons'
import { boardPath, expectedFields, useWorkspace } from './workspace'
import type { Board, BoardSummary, Camera, Card, CardFields, Change, Edit, Failure, Gesture, Inspector, ItemKind, Operation, Option, QueueEntry, ReviewItems, Session, Thread, Tool } from './workspace'
import './board.css'

const initialCamera = { x: 76, y: 71, scale: 1 }
const uid = () => globalThis.crypto.randomUUID()
const cameraKey = (id: string) => 'board-camera:' + id
function readStoredCamera(id: string): Camera | null {
  try {
    const raw = window.sessionStorage.getItem(cameraKey(id))
    if (!raw) return null
    const value = JSON.parse(raw) as Partial<Camera>
    if (typeof value.x !== 'number' || !Number.isFinite(value.x) ||
      typeof value.y !== 'number' || !Number.isFinite(value.y) ||
      typeof value.scale !== 'number' || !Number.isFinite(value.scale)) return null
    return { x: value.x, y: value.y, scale: clampScale(value.scale) }
  } catch { return null }
}
function storeCamera(id: string, camera: Camera) {
  try { window.sessionStorage.setItem(cameraKey(id), JSON.stringify(camera)) } catch { /* storage unavailable */ }
}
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



function gesturePatches(gesture: Gesture, x: number, y: number, snap: boolean): Record<string, Partial<CardFields>> | null {
  if (gesture.kind === 'pan' || gesture.kind === 'marquee') return null
  const dx = (x - gesture.x) / gesture.scale
  const dy = (y - gesture.y) / gesture.scale
  if (gesture.kind === 'move') {
    const lead = gesture.items[0]
    const delta = snapMoveDelta(lead, dx, dy, snap)
    return Object.fromEntries(gesture.items.map(item => [item.id, {
      x: Math.round(item.x + delta.dx), y: Math.round(item.y + delta.dy),
    }]))
  }
  return { [gesture.item.id]: resizePatch(gesture.item, dx, dy, snap) }
}

function isEditableTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || !!target.closest('input, textarea, select, [contenteditable="true"]')
}

function isInteractiveTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return false
  return isEditableTarget(target) || !!target.closest(
    'button, a, [role="button"], [role="radio"], [role="tab"], [role="menuitem"], [role="option"]',
  )
}

function useElementSize(ref: RefObject<HTMLElement | null>) {
  const [size, setSize] = useState({ width: 0, height: 0 })
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const measure = () => {
      const rect = node.getBoundingClientRect()
      setSize(previous => previous.width === rect.width && previous.height === rect.height
        ? previous : { width: rect.width, height: rect.height })
    }
    measure()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : undefined
    observer?.observe(node)
    window.addEventListener('resize', measure)
    return () => { observer?.disconnect(); window.removeEventListener('resize', measure) }
  }, [ref])
  return size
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

export function BoardWorkspace({ onOpenDesign, active = true, focusBoard }: {
  onOpenDesign: (id?: string) => void
  active?: boolean
  focusBoard?: string
}) {
  const [launch] = useState(() => new URLSearchParams(window.location.search))
  const workspace = useWorkspace(launch.get('board'), active)
  const narrow = useNarrowViewport()
  const { session, boards, board, boardId, connection, apply } = workspace
  const followedLaunch = useRef(false)
  const [camera, setCamera] = useState<Camera>(initialCamera)
  const [tool, setTool] = useState<Tool>('select')
  const [inspector, setInspector] = useState<Inspector>(null)
  const [selected, setSelected] = useState('')
  const [selection, setSelection] = useState<string[]>([])
  const [connectionStart, setConnectionStart] = useState('')
  const [creating, setCreating] = useState(false)
  const [dragging, setDragging] = useState<Record<string, Partial<CardFields>>>()
  const [marquee, setMarquee] = useState<{ x: number; y: number; width: number; height: number }>()
  const [connectPoint, setConnectPoint] = useState<Point>()
  const [snapToGrid, setSnapToGrid] = useState(true)
  const [minimapOpen, setMinimapOpen] = useState(true)
  const [finding, setFinding] = useState(false)
  const [spaceHeld, setSpaceHeld] = useState(false)
  const [resetEditor, setResetEditor] = useState(0)
  const [rename, setRename] = useState<{ title: string; revision: number }>()
  const [pinnedReview, setPinnedReview] = useState<string>()
  const [add, setAdd] = useState<'menu' | 'sheet' | null>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const toolbar = useRef<HTMLDivElement>(null)
  const stageSize = useElementSize(viewport)
  const gesture = useRef<Gesture | null>(null)
  const spaceDown = useRef(false)
  const skipNextFit = useRef(false)
  const selectedItem = board?.items.find(item => item.id === selected)
  const selectedThreads = board?.threads.filter(thread => thread.item_id === selected) ?? []
  const selectedItems = board?.items.filter(item => selection.includes(item.id)) ?? []
  const editing = session?.actor.role === 'admin' || session?.actor.role === 'editor'
  const shownItems = board?.items.map(item => dragging?.[item.id] ? { ...item, ...dragging[item.id] } : item) ?? []
  const itemsIndex = useMemo(() => new SpatialGrid(board?.items ?? [], 512), [board?.items])
  const availableBoards = boards.filter(item => item.id !== boardId).map(item => ({ value: 'board:' + item.id, label: item.title }))
  const artifacts = session?.manifest ? ['protocol', ...Object.keys(session.manifest.processes), ...Object.keys(session.manifest.diagrams)] : []
  useEffect(() => {
    if (active && focusBoard) workspace.select(focusBoard)
  }, [active, focusBoard])
  useEffect(() => {
    if (!active || !boardId) return
    const url = new URL(window.location.href)
    if (url.searchParams.get('board') === boardId) return
    url.searchParams.set('board', boardId)
    window.history.replaceState(window.history.state, '', url)
  }, [active, boardId])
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
    const saved = boardId ? readStoredCamera(boardId) : null
    skipNextFit.current = !!saved
    setCamera(saved ?? initialCamera)
    setTool('select')
    setInspector(null)
    setSelected('')
    setSelection([])
    setConnectionStart('')
    setConnectPoint(undefined)
    setMarquee(undefined)
    setDragging(undefined)
    setFinding(false)
    setRename(undefined)
    setPinnedReview(undefined)
  }, [boardId])

  useEffect(() => {
    if (!active || !boardId) return
    const timer = window.setTimeout(() => storeCamera(boardId, camera), 240)
    return () => window.clearTimeout(timer)
  }, [active, boardId, camera])

  useEffect(() => {
    if (narrow) setFinding(false)
  }, [narrow])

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
      setSelection([item])
      setInspector('item')
    }
  }, [board, launch])

  useEffect(() => {
    const target = viewport.current
    if (!target) return
    function wheel(event: WheelEvent) {
      if (!target) return
      event.preventDefault()
      const rect = target.getBoundingClientRect()
      // Trackpad and wheel scroll pan the canvas; Ctrl/Cmd+wheel and pinch zoom
      // around the pointer, matching the rest of the board's help sheet.
      if (event.ctrlKey || event.metaKey) {
        setCamera(view => zoomAround(view, view.scale * Math.exp(-event.deltaY * .0015),
          event.clientX - rect.left, event.clientY - rect.top))
        return
      }
      if (event.shiftKey) {
        setCamera(view => panBy(view, -(event.deltaX || event.deltaY), 0))
        return
      }
      setCamera(view => panBy(view, -event.deltaX, -event.deltaY))
    }
    target.addEventListener('wheel', wheel, { passive: false })
    return () => target.removeEventListener('wheel', wheel)
  }, [])

  const chooseTool = (mode: Tool) => { setTool(mode); setConnectionStart(''); setConnectPoint(undefined) }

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

  useShortcut('v', event => { event.preventDefault(); chooseTool('select') },
    { description: 'Select tool', when: () => active && !!board && !addOpen })
  useShortcut('h', event => { event.preventDefault(); chooseTool('pan') },
    { description: 'Pan tool', when: () => active && !!board && !addOpen })
  useShortcut('c', event => { event.preventDefault(); chooseTool('connect') },
    { description: 'Connect tool', when: () => active && !!board && editing && !addOpen })
  useShortcut('m', event => { event.preventDefault(); setMinimapOpen(open => !open) },
    { description: 'Toggle minimap', when: () => active && !!board && !addOpen })
  useShortcut('g', event => { event.preventDefault(); setSnapToGrid(snap => !snap) },
    { description: 'Toggle snap to grid', when: () => active && !!board && !addOpen })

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

  useEffect(() => {
    if (!active) return
    const stop = () => { spaceDown.current = false; setSpaceHeld(false) }
    const down = (event: globalThis.KeyboardEvent) => {
      if (event.code !== 'Space' || event.repeat || addOpen || isInteractiveTarget(event.target)) return
      if (event.defaultPrevented) return
      event.preventDefault()
      spaceDown.current = true
      setSpaceHeld(true)
    }
    const up = (event: globalThis.KeyboardEvent) => { if (event.code === 'Space') stop() }
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', stop)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', stop)
    }
  }, [active, addOpen])

  useEffect(() => {
    if (!active) return
    const press = (event: globalThis.KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey) {
        const key = event.key.toLowerCase()
        if (key === 'd') {
          if (isEditableTarget(event.target)) return
          event.preventDefault()
          if (editing && selection.length && !addOpen && !event.repeat) void duplicateSelection()
          return
        }
        if (key === 'f' && !event.shiftKey && !event.altKey) {
          if (isEditableTarget(event.target)) return
          if (!board?.items.length || narrow) return
          event.preventDefault()
          setFinding(true)
          return
        }
      }
    }
    window.addEventListener('keydown', press)
    return () => window.removeEventListener('keydown', press)
  }, [active, editing, selection, addOpen, board, narrow])

  function toggleSelection(id: string) {
    const next = selection.includes(id) ? selection.filter(item => item !== id) : [...selection, id]
    setSelection(next)
    setSelected(next.length === 1 ? next[0] : '')
    setInspector(null)
  }

  function clearSelection() {
    setSelection([])
    setSelected('')
  }

  async function duplicateSelection() {
    if (!board || !editing || !selection.length) return
    const originals = board.items.filter(item => selection.includes(item.id))
    if (!originals.length) return
    const taken = new Set(board.items.map(item => item.title))
    const created: string[] = []
    for (const source of originals) {
      const base = `${source.title.slice(0, 154)} copy`
      let title = base
      for (let index = 2; taken.has(title); index++) title = `${base} ${index}`
      taken.add(title)
      const id = uid()
      const item = {
        id, kind: source.kind, title, text: source.text, ref: source.ref,
        x: source.x + 24, y: source.y + 24, width: source.width, height: source.height,
      }
      if (!await apply({ kind: 'item_add', item })) break
      created.push(id)
    }
    if (created.length) {
      setSelection(created)
      setSelected(created.length === 1 ? created[0] : '')
      setInspector(null)
    }
  }

  // Opening from a click must not fit: the click lands in the frame that also
  // shows the inspector, so a fit here would hide the card being inspected.
  function openItem(item: Card) {
    if (tool === 'connect' && editing) {
      if (!connectionStart) {
        setConnectionStart(item.id)
        setConnectPoint(undefined)
        return
      }
      if (connectionStart === item.id) { setConnectionStart(''); setConnectPoint(undefined); return }
      const from = connectionStart
      setConnectionStart('')
      setConnectPoint(undefined)
      void apply({ kind: 'link_add', link: { id: uid(), from, to: item.id, label: '' } })
      return
    }
    setSelection([item.id])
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
      setSelection([item.id])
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
    if (event.shiftKey) toggleSelection(item.id)
    else openItem(item)
  }

  function startGesture(event: PointerEvent<HTMLElement>, item?: Card, resizing = false) {
    if (event.button !== 0 && event.button !== 1) return
    if (finding) setFinding(false)
    const context = { pointer: event.pointerId, x: event.clientX, y: event.clientY, scale: camera.scale }
    if (item) {
      event.stopPropagation()
      if (tool === 'connect') { event.preventDefault(); openItem(item); return }
      if (resizing && editing && tool === 'select' && event.button === 0) {
        if (!selection.includes(item.id)) {
          setSelection([item.id])
          setSelected(item.id)
          setInspector(null)
        }
        gesture.current = { ...context, kind: 'resize', item }
      } else if (tool === 'pan' || event.button === 1 || spaceDown.current) {
        gesture.current = { ...context, kind: 'pan', camera }
      } else if (tool === 'select' && event.button === 0 && (event.shiftKey || event.metaKey || event.ctrlKey)) {
        event.preventDefault()
        toggleSelection(item.id)
        return
      } else if (editing && tool === 'select' && event.button === 0) {
        let activeItems: Card[]
        if (selection.includes(item.id) && selection.length > 0) {
          activeItems = board?.items.filter(candidate => selection.includes(candidate.id)) ?? [item]
        } else {
          setSelection([item.id])
          setSelected(item.id)
          setInspector(null)
          activeItems = [item]
        }
        activeItems = [item, ...activeItems.filter(candidate => candidate.id !== item.id)]
        gesture.current = { ...context, kind: 'move', items: activeItems }
      } else {
        openItem(item)
        return
      }
    } else {
      const background = event.target === event.currentTarget || (event.target as HTMLElement).classList.contains('board-world')
      if (!background && event.button !== 1) return
      if (event.button === 1 || tool === 'pan' || spaceDown.current) {
        gesture.current = { ...context, kind: 'pan', camera }
      } else if (tool === 'connect') {
        setConnectionStart('')
        setConnectPoint(undefined)
        return
      } else if (tool === 'select' && event.button === 0) {
        const bounds = viewport.current?.getBoundingClientRect()
        if (!bounds) return
        gesture.current = { ...context, kind: 'marquee' }
        setMarquee({ x: event.clientX - bounds.left, y: event.clientY - bounds.top, width: 0, height: 0 })
      } else return
    }
    try { viewport.current?.setPointerCapture(event.pointerId) } catch { /* A released pointer can finish before capture. */ }
  }

  function moveGesture(event: PointerEvent<HTMLDivElement>) {
    const current = gesture.current
    if (!current || current.pointer !== event.pointerId) return
    if (current.kind === 'pan') {
      setCamera({ ...current.camera, x: current.camera.x + event.clientX - current.x,
        y: current.camera.y + event.clientY - current.y })
    } else if (current.kind === 'marquee') {
      const bounds = viewport.current?.getBoundingClientRect()
      if (!bounds) return
      setMarquee(marqueeRect(
        { x: current.x - bounds.left, y: current.y - bounds.top },
        { x: event.clientX - bounds.left, y: event.clientY - bounds.top },
      ))
    } else {
      const patches = gesturePatches(current, event.clientX, event.clientY, snapToGrid)
      if (patches) setDragging(patches)
    }
  }

  function trackConnect(event: PointerEvent<HTMLDivElement>) {
    if (tool !== 'connect' || !connectionStart) {
      if (connectPoint) setConnectPoint(undefined)
      return
    }
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds) return
    setConnectPoint(screenToWorld(camera, event.clientX - bounds.left, event.clientY - bounds.top))
  }

  function finishGesture(event: PointerEvent<HTMLDivElement>, cancelled = false) {
    const current = gesture.current
    if (!current || current.pointer !== event.pointerId) return
    gesture.current = null
    if (cancelled) {
      setDragging(undefined)
      setMarquee(undefined)
      return
    }
    if (current.kind === 'pan') return
    if (current.kind === 'marquee') {
      const bounds = viewport.current?.getBoundingClientRect()
      const screen = bounds ? marqueeRect(
        { x: current.x - bounds.left, y: current.y - bounds.top },
        { x: event.clientX - bounds.left, y: event.clientY - bounds.top },
      ) : null
      setMarquee(undefined)
      const moved = Math.abs(event.clientX - current.x) + Math.abs(event.clientY - current.y) >= 4
      if (moved && screen && screen.width > 0 && screen.height > 0) {
        const start = screenToWorld(camera, screen.x, screen.y)
        const end = screenToWorld(camera, screen.x + screen.width, screen.y + screen.height)
        const ids = selectInMarquee(shownItems, {
          x: start.x, y: start.y, width: end.x - start.x, height: end.y - start.y,
        }, false, itemsIndex)
        setSelection(ids)
        setSelected(ids.length === 1 ? ids[0] : '')
        setInspector(null)
        setConnectionStart('')
        setConnectPoint(undefined)
      } else {
        clearSelection()
        setInspector(null)
        setConnectionStart('')
        setConnectPoint(undefined)
      }
      return
    }
    if (Math.abs(event.clientX - current.x) + Math.abs(event.clientY - current.y) < 4) {
      setDragging(undefined)
      // A stationary press on a card is a click: select it and open its details.
      // A resize corner only ever resizes, so it never opens anything.
      if (current.kind === 'move') openItem(current.items[0])
      return
    }
    const patches = gesturePatches(current, event.clientX, event.clientY, snapToGrid)
    if (!patches) return
    const overlay = patches
    setDragging(overlay)
    const entries = current.kind === 'move' ? current.items : [current.item]
    const jobs = entries.map(item => {
      const patch = patches[item.id]
      if (!patch) return Promise.resolve(undefined)
      return apply({ kind: 'item_edit', item_id: item.id, patch,
        expected: expectedFields(item, patch) })
    })
    void Promise.all(jobs).finally(() => setDragging(previous => previous === overlay ? undefined : previous))
  }

  function moveByKey(event: KeyboardEvent<HTMLElement>, item: Card) {
    const movement: Record<string, number[]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
    const direction = movement[event.key]
    if (!direction || !editing) return
    event.preventDefault()
    const step = event.shiftKey ? 48 : 16
    const moving = selection.includes(item.id) && selectedItems.length > 1 ? selectedItems : [item]
    for (const target of moving) {
      const patch = { x: target.x + step * direction[0], y: target.y + step * direction[1] }
      void apply({ kind: 'item_edit', item_id: target.id, patch, expected: expectedFields(target, patch) })
    }
  }

  function zoom(amount: number) {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds) return
    setCamera(view => zoomAround(view, view.scale * amount, bounds.width / 2, bounds.height / 2))
  }

  const fitInsets = () => ({
    top: 62,
    bottom: Math.max(88, (toolbar.current?.offsetHeight ?? 44) + 46),
    left: 48,
    right: 48,
  })

  function fit(items = board?.items) {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds || !items?.length) { setCamera(initialCamera); return }
    setCamera(fitCamera({ width: bounds.width, height: bounds.height }, items, fitInsets()))
  }

  function centerOn(point: Point) {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!bounds) return
    setCamera(view => ({ ...view,
      x: bounds.width / 2 - point.x * view.scale,
      y: bounds.height / 2 - point.y * view.scale }))
  }

  function jumpToItem(item: Card) {
    const bounds = viewport.current?.getBoundingClientRect()
    setSelection([item.id])
    setSelected(item.id)
    setInspector(null)
    setFinding(false)
    if (!bounds) return
    const scale = Math.max(camera.scale, .8)
    setCamera({
      scale,
      x: bounds.width / 2 - (item.x + item.width / 2) * scale,
      y: bounds.height / 2 - (item.y + item.height / 2) * scale,
    })
  }

  const fittedBoard = useRef('')
  const inspectorOpen = inspector !== null
  useEffect(() => {
    const bounds = viewport.current?.getBoundingClientRect()
    if (!board?.items.length || !bounds || fittedBoard.current === board.id) return
    if (inspectorOpen || !workspace.takeFit()) return
    fittedBoard.current = board.id
    if (skipNextFit.current) {
      skipNextFit.current = false
      return
    }
    const size = { width: bounds.width, height: bounds.height }
    if (contentFits(size, board.items, fitInsets())) return
    setCamera(fitCamera(size, board.items, fitInsets()))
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
          if (yes && await apply({ kind: 'item_remove', item_id: selectedItem.id, expected_revision: board.revision })) {
            setInspector(null)
            clearSelection()
          }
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

  const boardSidebar = <BoardSidebar boards={boards} boardId={boardId} editing={!!editing}
    session={session} onSelect={workspace.select} onCreate={() => setCreating(true)} />
  const cullOffscreen = shownItems.length > 120 && stageSize.width > 0 && stageSize.height > 0
  const visibleIds = cullOffscreen
    ? new Set(itemsIndex.query(viewportWorldRect(camera, stageSize.width, stageSize.height, 800))
      .map(item => item.id)) : null
  const renderedItems = visibleIds
    ? shownItems.filter(item => visibleIds.has(item.id) || selection.includes(item.id) || dragging?.[item.id] !== undefined)
    : shownItems
  const showSelectionBar = selection.length > 0 && (selection.length > 1 || inspector !== 'item')
  const compactStage = stageSize.width > 0 && stageSize.width < 760
  const showMinimap = !narrow && minimapOpen && stageSize.width >= 840 && !!board && board.items.length > 0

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
    <main className="board-space" data-compact={compactStage || undefined}>
      <section className="board-stage" aria-label="Sketch board" {...inertWhen(narrow && inspectorOpen)}>
        <div className="board-canvas" ref={viewport} data-tool={tool} data-space={spaceHeld || undefined} hidden={narrow}
          onPointerDown={event => startGesture(event)}
          onPointerMove={event => { moveGesture(event); trackConnect(event) }}
          onPointerLeave={() => { if (connectPoint) setConnectPoint(undefined) }}
          onPointerUp={event => finishGesture(event)}
          onPointerCancel={event => finishGesture(event, true)} tabIndex={0}
          aria-label="Board canvas" style={{
            backgroundPosition: `${camera.x}px ${camera.y}px`,
            backgroundSize: `${Math.max(6, DOT_STEP * camera.scale)}px ${Math.max(6, DOT_STEP * camera.scale)}px`,
          }} onKeyDown={event => {
            if (event.key === 'Escape') {
              chooseTool('select')
              setInspector(null)
              clearSelection()
            }
            if (event.currentTarget !== event.target) return
            if (event.key === '+' || event.key === '=') { event.preventDefault(); zoom(1.2); return }
            if (event.key === '-') { event.preventDefault(); zoom(1 / 1.2); return }
            if (event.key === '0') { event.preventDefault(); fit(); return }
            const pans: Record<string, [number, number]> = {
              ArrowLeft: [1, 0], ArrowRight: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1],
            }
            const pan = pans[event.key]
            if (pan) {
              event.preventDefault()
              const step = event.shiftKey ? 120 : 40
              setCamera(view => panBy(view, pan[0] * step, pan[1] * step))
            }
          }}>
          <div className="board-world" style={{ transform: `translate(${camera.x}px,${camera.y}px) scale(${camera.scale})` }}>
            <BoardConnections items={shownItems} links={board?.links ?? []} selectedIds={selection}
              connectionStart={connectionStart} connectPoint={connectPoint} />
            {[...renderedItems].sort((a, b) => Number(b.kind === 'frame') - Number(a.kind === 'frame')).map(item => {
              const comments = board?.threads.filter(thread => thread.item_id === item.id && !thread.resolved).length ?? 0
              const linked = linkedBoardFor(item)
              const summary = item.ref ? refSummary(item.ref, session, linked) : ''
              const itemReviews = reviewsForItem(item.id)
              const blockedReview = itemReviews.find(review => review.blocked)
              const badgeReview = blockedReview ?? itemReviews[0]
              const itemReviewLabel = blockedReview ? 'Blocked' : itemReviews.length ? 'In review' : ''
              return <article key={item.id} data-kind={item.kind} className="board-card"
                data-selected={selection.includes(item.id)}
                data-from={connectionStart === item.id}
                style={{ left: item.x, top: item.y, width: item.width, height: item.height }}
                onPointerDown={event => {
                  const control = (event.target as HTMLElement).closest('button')
                  if (control && !control.classList.contains('board-card-handle')) return
                  startGesture(event, item)
                }}>
                {item.kind !== 'frame' && (['top', 'right', 'bottom', 'left'] as const).map(side =>
                  <span key={side} className="board-port" data-side={side} aria-hidden="true" />)}
                <Button className="board-card-handle" onKeyDown={event => activateByKey(event, item)} onClick={event => {
                    if (event.detail === 0) openItem(item)
                  }}
                  aria-label={'Select ' + item.title}>
                  <span className="board-card-icon" aria-hidden="true">
                    <Icon name={item.kind === 'mermaid' ? 'diagram' : item.kind === 'link' ? 'external'
                      : item.kind === 'note' ? 'note' : item.kind === 'frame' ? 'frame' : 'process'} size={14} />
                  </span>
                  <strong>{item.title}</strong>
                  {comments > 0 && <small aria-label={`${comments} open threads`}>{comments}</small>}
                </Button>
                {item.kind === 'mermaid' && item.text.trim()
                  ? <div className="board-mermaid-card"><Diagram source={item.text} /></div>
                  : item.text && <CardBody text={item.text} />}
                {!item.text && summary && <span className="board-card-meta" title={summary}>{summary}</span>}
                {(() => {
                  const artifactChip = artifactStatusChip(session, item, itemReviews.length > 0)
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
                  <span className="board-resize-grip" aria-hidden="true" /></Button>}
              </article>
            })}
          </div>
          {marquee && (marquee.width > 0 || marquee.height > 0) && <div className="board-marquee" aria-hidden="true" style={{
            left: marquee.x, top: marquee.y, width: marquee.width, height: marquee.height,
          }} />}
        </div>
        {showMinimap && board && <BoardMinimap items={shownItems} links={board.links} camera={camera}
          viewport={stageSize} selectedIds={selection} onNavigate={centerOn} />}
        {showSelectionBar && board && !narrow && <div className="board-selection-bar" role="toolbar" aria-label="Selection actions">
          <span className="board-selection-count"><strong>{selection.length}</strong> selected</span>
          <Button onClick={() => fit(selectedItems)}>Zoom to selection</Button>
          {editing && <Button onClick={() => { void duplicateSelection() }}><Icon name="copy" size={14} />Duplicate</Button>}
          <Button aria-label="Clear selection" title="Clear selection" onClick={() => {
            clearSelection()
            if (inspector === 'item') setInspector(null)
          }}>×</Button>
        </div>}
        {board && !narrow && <div className="board-view-options" role="group" aria-label="Canvas view">
          <Button aria-label="Find item" title="Find a card (Ctrl/⌘ F)" disabled={!board.items.length}
            onClick={() => setFinding(true)}><Icon name="search" size={15} /></Button>
          <Button aria-pressed={snapToGrid} aria-label="Snap to grid" title={snapToGrid ? 'Snap to grid on (G)' : 'Snap to grid off (G)'}
            onClick={() => setSnapToGrid(snap => !snap)}><Icon name="grid" size={15} /></Button>
          <Button aria-pressed={minimapOpen} aria-label="Minimap" title={minimapOpen ? 'Hide minimap (M)' : 'Show minimap (M)'}
            onClick={() => setMinimapOpen(open => !open)}><Icon name="map" size={15} /></Button>
        </div>}
        {board && finding && !narrow && <BoardFind items={board.items} onSelect={jumpToItem}
          onClose={() => setFinding(false)} />}
        {board && !board.items.length && <div className="board-empty">
          <div className="board-empty-art" aria-hidden="true"><Mosaic /></div>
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
          <p className="board-empty-hint">Press <kbd>A</kbd> to add · hold <kbd>Space</kbd> to pan · <kbd>Ctrl/⌘</kbd> + scroll to zoom</p>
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
            const chip = linked?.review_status
              ? reviewStatusLabel(linked.review_status.status)
              : artifactStatusChip(session, item, itemReviews.length > 0)
            return <li key={item.id}>
              <button onClick={() => openItem(item)} data-selected={selection.includes(item.id) || selected === item.id}>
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
