import {
  useCallback,
  useEffect,
  useReducer,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react'
import { fitCamera, zoomAround } from '../boardEngine'
import type { Board, Camera, Tool } from '../workspace'
import { step, type ControllerEvent, type ControllerState, type Preview } from './controller'
import { drawScene } from './render'
import { createSceneState, sceneReducer, type SceneAction, type SceneState } from './reducer'
import { sceneFromBoard, type Scene } from './scene'

export type CanvasHostProps = {
  board: Board
  camera: Camera
  onCameraChange: (camera: Camera) => void
  tool: Tool
  snapToGrid: boolean
  onDispatch: (actions: SceneAction[]) => void
  onSelectionChange: (ids: string[]) => void
  selectedIds?: string[]
  onToolChange?: (tool: Tool) => void
  onSnapChange?: (snapToGrid: boolean) => void
  onOpenItem: (id: string) => void
  onDuplicateRequest: (ids: string[]) => void
  onUndoRequest: () => void
  onRedoRequest: () => void
  onToggleMinimap: () => void
  ids?: () => string
  className?: string
  'aria-label'?: string
  children?: ReactNode
}

type HostSceneAction = SceneAction | { type: 'replace-scene'; sceneState: SceneState }

type ControllerExtras = {
  selection: string[]
  preview: Preview
  gesture: ControllerState['gesture']
  spaceHeld: boolean
  hoverId: string | null
  tool: Tool
  snapToGrid: boolean
}

function hostSceneReducer(state: SceneState, action: HostSceneAction): SceneState {
  return action.type === 'replace-scene' ? action.sceneState : sceneReducer(state, action)
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || !!target.closest('input, textarea, select, [contenteditable="true"]')
}

function sameIds(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((id, index) => id === b[index])
}

function sameCamera(a: Camera, b: Camera): boolean {
  return a.x === b.x && a.y === b.y && a.scale === b.scale
}

// The local reducer never bumps the board summary revision, while an echoed
// board always carries the newer one, so the digest ignores that one field.
function sceneDigest(scene: Scene): string {
  return JSON.stringify({ ...scene, board: { ...scene.board, revision: 0 } })
}

function displayScene(scene: Scene, preview: Preview): Scene {
  if (preview.kind === 'drag') {
    const offsets = new Map(preview.offsets.map(offset => [offset.id, offset]))
    return {
      ...scene,
      nodes: scene.nodes.map(node => {
        const offset = offsets.get(node.id)
        return offset ? { ...node, x: node.x + offset.dx, y: node.y + offset.dy } : node
      }),
    }
  }
  if (preview.kind === 'resize') {
    return {
      ...scene,
      nodes: scene.nodes.map(node => (
        node.id === preview.id ? { ...node, width: preview.width, height: preview.height } : node
      )),
    }
  }
  return scene
}

export function CanvasHost(props: CanvasHostProps) {
  const { board, camera, tool, snapToGrid, className, children } = props
  const ariaLabel = props['aria-label'] ?? 'Board canvas'

  const wrapperRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)

  const [sceneState, dispatchScene] = useReducer(
    hostSceneReducer,
    board,
    (initial: Board) => createSceneState(sceneFromBoard(initial)),
  )
  const [selection, setSelectionState] = useState<string[]>([])
  const [preview, setPreviewState] = useState<Preview>({ kind: 'none' })
  const [size, setSize] = useState({ width: 0, height: 0 })

  const sceneStateRef = useRef(sceneState)
  sceneStateRef.current = sceneState
  const cameraRef = useRef(camera)
  cameraRef.current = camera
  const sizeRef = useRef(size)
  sizeRef.current = size
  const callbacksRef = useRef(props)
  callbacksRef.current = props
  const idsRef = useRef(props.ids ?? (() => globalThis.crypto.randomUUID()))
  if (props.ids) idsRef.current = props.ids

  const extrasRef = useRef<ControllerExtras>({
    selection: [],
    preview: { kind: 'none' },
    gesture: null,
    spaceHeld: false,
    hoverId: null,
    tool,
    snapToGrid,
  })
  const previousToolRef = useRef(tool)
  if (previousToolRef.current !== tool) {
    previousToolRef.current = tool
    extrasRef.current.tool = tool
  }
  const previousSnapRef = useRef(snapToGrid)
  if (previousSnapRef.current !== snapToGrid) {
    previousSnapRef.current = snapToGrid
    extrasRef.current.snapToGrid = snapToGrid
  }

  const adoptedBoardIdRef = useRef(board.id)
  const lastDispatchedSceneRef = useRef<Scene>(sceneState.scene)
  const pendingBoardRef = useRef<Board | null>(null)

  const adoptBoard = useCallback((incoming: Board) => {
    const incomingScene = sceneFromBoard(incoming)
    const isNewBoard = incoming.id !== adoptedBoardIdRef.current
    if (!isNewBoard) {
      if (sceneDigest(incomingScene) === sceneDigest(lastDispatchedSceneRef.current)) {
        pendingBoardRef.current = null
        return
      }
      if (extrasRef.current.gesture) {
        pendingBoardRef.current = incoming
        return
      }
    }
    pendingBoardRef.current = null
    adoptedBoardIdRef.current = incoming.id
    lastDispatchedSceneRef.current = incomingScene
    const nextSceneState = createSceneState(incomingScene)
    sceneStateRef.current = nextSceneState
    dispatchScene({ type: 'replace-scene', sceneState: nextSceneState })
    extrasRef.current.gesture = null
    extrasRef.current.hoverId = null
    if (extrasRef.current.preview.kind !== 'none') {
      extrasRef.current.preview = { kind: 'none' }
      setPreviewState({ kind: 'none' })
    }
    const live = new Set(incomingScene.nodes.map(node => node.id))
    const nextSelection = extrasRef.current.selection.filter(id => live.has(id))
    if (!sameIds(nextSelection, extrasRef.current.selection)) {
      extrasRef.current.selection = nextSelection
      setSelectionState(nextSelection)
      if (callbacksRef.current.selectedIds === undefined) {
        callbacksRef.current.onSelectionChange([...nextSelection])
      }
    }
  }, [])

  useEffect(() => {
    adoptBoard(board)
  }, [board, adoptBoard])

  const controlledSelection = props.selectedIds
  useEffect(() => {
    if (controlledSelection === undefined) return
    if (sameIds(controlledSelection, extrasRef.current.selection)) return
    extrasRef.current.selection = [...controlledSelection]
    setSelectionState([...controlledSelection])
  }, [controlledSelection])

  const runStep = useCallback((event: ControllerEvent) => {
    const callbacks = callbacksRef.current
    const base: ControllerState = {
      sceneState: sceneStateRef.current,
      camera: cameraRef.current,
      selection: extrasRef.current.selection,
      tool: extrasRef.current.tool,
      gesture: extrasRef.current.gesture,
      spaceHeld: extrasRef.current.spaceHeld,
      hoverId: extrasRef.current.hoverId,
      snapToGrid: extrasRef.current.snapToGrid,
      ids: idsRef.current,
    }
    const hadGesture = base.gesture !== null
    const { state: next, effects } = step(base, event)

    extrasRef.current = {
      selection: next.selection,
      preview: extrasRef.current.preview,
      gesture: next.gesture,
      spaceHeld: next.spaceHeld,
      hoverId: next.hoverId,
      tool: next.tool,
      snapToGrid: next.snapToGrid,
    }
    if (next.sceneState !== base.sceneState) {
      sceneStateRef.current = next.sceneState
      dispatchScene({ type: 'replace-scene', sceneState: next.sceneState })
    }
    if (!sameIds(next.selection, base.selection)) setSelectionState([...next.selection])

    const dispatchActions: SceneAction[] = []
    for (const effect of effects) {
      if (effect.type === 'dispatch') {
        dispatchActions.push(effect.action)
      } else if (effect.type === 'selection-changed') {
        callbacks.onSelectionChange([...effect.selection])
      } else if (effect.type === 'preview') {
        extrasRef.current.preview = effect.preview
        setPreviewState(effect.preview)
      } else if (effect.type === 'duplicate-request') {
        callbacks.onDuplicateRequest([...effect.ids])
      } else if (effect.type === 'undo-request') {
        callbacks.onUndoRequest()
      } else if (effect.type === 'redo-request') {
        callbacks.onRedoRequest()
      } else if (effect.type === 'open-item') {
        callbacks.onOpenItem(effect.id)
      } else if (effect.type === 'toggle-minimap') {
        callbacks.onToggleMinimap()
      }
    }
    if (dispatchActions.length) {
      lastDispatchedSceneRef.current = next.sceneState.scene
      callbacks.onDispatch(dispatchActions)
    }
    if (!sameCamera(next.camera, base.camera)) callbacks.onCameraChange(next.camera)
    if (next.tool !== base.tool) callbacks.onToolChange?.(next.tool)
    if (next.snapToGrid !== base.snapToGrid) callbacks.onSnapChange?.(next.snapToGrid)

    if (hadGesture && next.gesture === null && pendingBoardRef.current) {
      const pending = pendingBoardRef.current
      pendingBoardRef.current = null
      adoptBoard(pending)
    }
  }, [adoptBoard])

  useEffect(() => {
    const clearSpace = () => runStep({ type: 'key', key: ' ', phase: 'up' })
    window.addEventListener('blur', clearSpace)
    return () => window.removeEventListener('blur', clearSpace)
  }, [runStep])

  useEffect(() => {
    const node = wrapperRef.current
    if (!node) return
    const measure = (entries?: readonly { contentRect: { width: number; height: number } }[]) => {
      const entry = entries?.[0]
      const rect = entry
        ? { width: entry.contentRect.width, height: entry.contentRect.height }
        : node.getBoundingClientRect()
      setSize(previous => (
        previous.width === rect.width && previous.height === rect.height
          ? previous
          : { width: rect.width, height: rect.height }
      ))
    }
    measure()
    if (typeof ResizeObserver !== 'function') return
    const observer = new ResizeObserver(entries => measure(entries))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.max(0, Math.round(size.width * dpr))
    canvas.height = Math.max(0, Math.round(size.height * dpr))
    canvas.style.width = `${size.width}px`
    canvas.style.height = `${size.height}px`
  }, [size])

  const drawNow = useCallback(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const currentPreview = extrasRef.current.preview
    drawScene(
      ctx,
      displayScene(sceneStateRef.current.scene, currentPreview),
      cameraRef.current,
      { width: sizeRef.current.width, height: sizeRef.current.height },
      {
        selectedIds: extrasRef.current.selection,
        connectFromId: currentPreview.kind === 'connect' ? currentPreview.fromId : null,
        marquee: currentPreview.kind === 'marquee' ? currentPreview.rect : null,
        pinnedIds: [],
        pixelRatio: window.devicePixelRatio || 1,
      },
    )
  }, [])

  useEffect(() => {
    let cancelled = false
    let rafId: number | null = null
    const draw = () => {
      if (!cancelled) drawNow()
    }
    if (typeof requestAnimationFrame === 'function') rafId = requestAnimationFrame(draw)
    else draw()
    return () => {
      cancelled = true
      if (rafId !== null && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId)
    }
  }, [sceneState, selection, preview, camera, size, drawNow])

  function canvasPoint(event: ReactPointerEvent<HTMLDivElement>) {
    const rect = canvasRef.current?.getBoundingClientRect() ?? event.currentTarget.getBoundingClientRect()
    return { x: event.clientX - rect.left, y: event.clientY - rect.top }
  }

  // The wrapper hosts the canvas and its overlays. Only the canvas itself and
  // the card handles start controller gestures; other overlay controls (the
  // review badge, the ref link) keep their own clicks and never drag a card.
  function forwardsToCanvas(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.target === canvasRef.current) return true
    const target = event.target
    const handle = target instanceof Element ? target.closest('.board-card-handle') : null
    return handle !== null && event.currentTarget.contains(handle)
  }

  function onPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (!forwardsToCanvas(event)) return
    try {
      event.currentTarget.setPointerCapture?.(event.pointerId)
    } catch {
      // A released pointer can finish before capture lands.
    }
    const point = canvasPoint(event)
    runStep({
      type: 'pointerdown',
      x: point.x,
      y: point.y,
      button: event.button,
      shiftKey: event.shiftKey,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
    })
  }

  function onPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    const point = canvasPoint(event)
    runStep({ type: 'pointermove', x: point.x, y: point.y, buttons: event.buttons })
  }

  function onPointerUp(event: ReactPointerEvent<HTMLDivElement>) {
    const point = canvasPoint(event)
    runStep({ type: 'pointerup', x: point.x, y: point.y })
    try {
      if (event.currentTarget.hasPointerCapture?.(event.pointerId)) {
        event.currentTarget.releasePointerCapture?.(event.pointerId)
      }
    } catch {
      // Capture may already be gone.
    }
  }

  function onPointerCancel() {
    runStep({ type: 'pointercancel' })
  }

  function handleKeyDown(event: ReactKeyboardEvent<HTMLElement>) {
    if (isEditableTarget(event.target)) return
    const callbacks = callbacksRef.current
    if (!event.metaKey && !event.ctrlKey && !event.altKey) {
      const { width, height } = sizeRef.current
      if (event.key === '+' || event.key === '=') {
        event.preventDefault()
        callbacks.onCameraChange(
          zoomAround(cameraRef.current, cameraRef.current.scale * 1.2, width / 2, height / 2),
        )
        return
      }
      if (event.key === '-') {
        event.preventDefault()
        callbacks.onCameraChange(
          zoomAround(cameraRef.current, cameraRef.current.scale / 1.2, width / 2, height / 2),
        )
        return
      }
      if (event.key === '0') {
        event.preventDefault()
        callbacks.onCameraChange(fitCamera(sizeRef.current, sceneStateRef.current.scene.nodes))
        return
      }
    }
    if (event.key === ' ' || event.key.startsWith('Arrow')) event.preventDefault()
    runStep({
      type: 'key',
      key: event.key,
      shiftKey: event.shiftKey,
      metaKey: event.metaKey,
      ctrlKey: event.ctrlKey,
      repeat: event.repeat,
    })
  }

  function handleKeyUp(event: ReactKeyboardEvent<HTMLElement>) {
    if (isEditableTarget(event.target)) return
    if (event.key !== ' ' && event.key !== 'Space') return
    event.preventDefault()
    runStep({ type: 'key', key: event.key, phase: 'up' })
  }

  return (
    <div
      ref={wrapperRef}
      className={className}
      style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}
      onKeyDown={event => {
        if (event.target === canvasRef.current) return
        handleKeyDown(event)
      }}
      onKeyUp={event => {
        if (event.target === canvasRef.current) return
        handleKeyUp(event)
      }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
    >
      <canvas
        ref={canvasRef}
        tabIndex={0}
        aria-label={ariaLabel}
        style={{ display: 'block', touchAction: 'none', width: `${size.width}px`, height: `${size.height}px` }}
        onKeyDown={handleKeyDown}
        onKeyUp={handleKeyUp}
      />
      {children}
    </div>
  )
}
