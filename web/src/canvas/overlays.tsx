import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'
import { Button } from '@ui-sdk/react/button'
import { Diagram } from '../App'
import { artifactStatusChip, openRefLabel, refSummary, reviewStatusLabel } from '../boardMeta'
import { SpatialGrid, viewportWorldRect } from '../boardEngine'
import { Icon } from '../icons'
import type { BoardSummary, Camera, Card, ReviewItems, Session, Thread } from '../workspace'

export function reviewBadgeInfo(reviews: ReviewItems[]) {
  const blockedReview = reviews.find(review => review.blocked)
  return {
    blockedReview,
    badgeReview: blockedReview ?? reviews[0],
    label: blockedReview ? 'Blocked' : reviews.length ? 'In review' : '',
  }
}

export function CardBody({ text, style }: { text: string; style?: CSSProperties }) {
  const ref = useRef<HTMLParagraphElement>(null)
  const [clipped, setClipped] = useState(false)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const measure = () => {
      const style = getComputedStyle(node)
      const room = node.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)
      const fits = room > 0 && node.scrollHeight <= room + 1
      setClipped(!fits)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [text])
  return <p ref={ref} style={style} data-clipped={clipped || undefined} title={clipped ? text : undefined}>{text}</p>
}

function stopGestureKeys(event: KeyboardEvent<HTMLElement>) {
  if (event.key === ' ' || event.key === 'Enter' || event.key.startsWith('Arrow')) {
    event.stopPropagation()
  }
}

const BODY_BACKGROUND = '#faf9f5'
const GRIP_CUTOUT = 'polygon(0 0, 100% 0, 100% calc(100% - 34px), calc(100% - 34px) calc(100% - 34px), calc(100% - 34px) 100%, 0 100%)'

export type NodeOverlaysProps = {
  items: Card[]
  camera: Camera
  viewport: { width: number; height: number }
  selectedIds: string[]
  session: Session | undefined
  threads: Thread[]
  linkedBoardFor: (item: Card) => BoardSummary | undefined
  reviewsForItem: (itemId: string) => ReviewItems[]
  onOpenItem: (item: Card) => void
  onCardKeyDown: (event: KeyboardEvent<HTMLElement>, item: Card) => void
  onOpenRef: (ref: string) => void
  onOpenReview: (reviewId?: string) => void
}

export function NodeOverlays({
  items, camera, viewport, selectedIds, session, threads,
  linkedBoardFor, reviewsForItem, onOpenItem, onCardKeyDown, onOpenRef, onOpenReview,
}: NodeOverlaysProps) {
  const visibleItems = useMemo(() => {
    if (items.length <= 120 || viewport.width <= 0 || viewport.height <= 0) return items
    const visible = new Set(new SpatialGrid(items, 512)
      .query(viewportWorldRect(camera, viewport.width, viewport.height, 800))
      .map(item => item.id))
    return items.filter(item => visible.has(item.id) || selectedIds.includes(item.id))
  }, [items, camera, viewport, selectedIds])

  const openThreadCounts = useMemo(() => {
    const counts = new Map<string, number>()
    for (const thread of threads) {
      if (!thread.resolved) counts.set(thread.item_id, (counts.get(thread.item_id) ?? 0) + 1)
    }
    return counts
  }, [threads])

  const ordered = [...visibleItems].sort(
    (a, b) => Number(b.kind === 'frame') - Number(a.kind === 'frame'),
  )

  return <div className="board-world" style={{
    transform: `translate(${camera.x}px,${camera.y}px) scale(${camera.scale})`,
    pointerEvents: 'none',
  }}>
    {ordered.map(item => {
      const comments = openThreadCounts.get(item.id) ?? 0
      const linked = linkedBoardFor(item)
      const summary = item.ref ? refSummary(item.ref, session, linked) : ''
      const itemReviews = reviewsForItem(item.id)
      const { blockedReview, badgeReview, label: itemReviewLabel } = reviewBadgeInfo(itemReviews)
      const artifactChip = artifactStatusChip(session, item, itemReviews.length > 0)
      const hasBadges = !!(linked?.review_status || item.ref?.startsWith('review:') || itemReviews.length || artifactChip)
      const isFrame = item.kind === 'frame'
      const gripSelected = selectedIds.length === 1 && selectedIds[0] === item.id && !isFrame
      const bodyStyle: CSSProperties = {
        backgroundColor: BODY_BACKGROUND,
        ...(gripSelected ? { clipPath: GRIP_CUTOUT } : {}),
      }
      return <article key={item.id} data-kind={item.kind} className="board-card"
        data-selected={selectedIds.includes(item.id) || undefined}
        style={{
          left: item.x, top: item.y, width: item.width, height: item.height,
          pointerEvents: 'none', background: 'transparent', borderColor: 'transparent', boxShadow: 'none',
        }}>
        <Button className="board-card-handle" style={{ pointerEvents: 'none' }}
          onKeyDown={event => onCardKeyDown(event, item)}
          onClick={event => { if (event.detail === 0) onOpenItem(item) }}
          aria-label={'Select ' + item.title}>
          <span className="board-card-icon" aria-hidden="true">
            <Icon name={item.kind === 'mermaid' ? 'diagram' : item.kind === 'link' ? 'external'
              : item.kind === 'note' ? 'note' : item.kind === 'frame' ? 'frame' : 'process'} size={14} />
          </span>
          {/* The canvas draws the visible title; this copy is the keyboard and AT name. */}
          <strong style={{ color: 'transparent' }}>{item.title}</strong>
          {comments > 0 && <small aria-label={`${comments} open threads`}>{comments}</small>}
        </Button>
        {!isFrame && (item.kind === 'mermaid' && item.text.trim()
          ? <div className="board-mermaid-card" style={bodyStyle}><Diagram source={item.text} /></div>
          : item.text && <CardBody text={item.text} style={bodyStyle} />)}
        {!isFrame && !item.text && summary && <span className="board-card-meta" title={summary}>{summary}</span>}
        {!isFrame && hasBadges && <div className="board-card-badges">
          {linked?.review_status && <span className="board-review-badge">{reviewStatusLabel(linked.review_status.status)}</span>}
          {item.ref?.startsWith('review:') && <span className="board-review-badge">Pinned review</span>}
          {itemReviews.length > 0 && <Button className="board-review-badge" style={{ pointerEvents: 'auto' }}
            data-blocked={blockedReview ? true : undefined}
            aria-label={`${itemReviewLabel}: ${badgeReview.title}`}
            onKeyDown={stopGestureKeys}
            onClick={() => onOpenReview(itemReviews.length === 1 ? itemReviews[0].id : undefined)}>{itemReviewLabel}</Button>}
          {artifactChip && <span className="board-review-badge" data-artifact-state={artifactChip.toLowerCase().replace(' ', '-')}>{artifactChip}</span>}
        </div>}
        {!isFrame && item.ref && <Button className="board-card-link" style={{
          pointerEvents: 'auto', ...(gripSelected ? { right: 36 } : {}),
        }} disabled={item.ref.startsWith('artifact:') && !session?.manifest}
          onKeyDown={stopGestureKeys}
          onClick={() => onOpenRef(item.ref!)}>{openRefLabel(item.ref)}</Button>}
      </article>
    })}
  </div>
}
