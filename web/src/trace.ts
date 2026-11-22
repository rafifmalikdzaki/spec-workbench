import type { WaterfallData, WaterfallDataItem } from '@ui-sdk/react/waterfall'

// A span as the server sends it. `started_at` is an ISO timestamp; the
// waterfall needs an offset in milliseconds from the trace's own start.
export type Span = {
  id: string
  parent: string | null
  name: string
  kind: string
  status: string
  started_at: string | null
  duration_ms: number
  error_type: string | null
  links: string[]
  metrics?: Record<string, number>
  attributes?: Record<string, string>
}

export type TraceSummary = {
  spanCount: number
  totalDurationMs: number
  validationTotal: number
  validationPassed: number
  errorCount: number
  metrics: Record<string, number>
}

export type SpanDiffRow = {
  kind: string
  name: string
  change: 'matched' | 'added' | 'removed'
  beforeMs: number | null
  afterMs: number | null
  deltaMs: number
  beforeStatus: string | null
  afterStatus: string | null
  statusChanged: boolean
}

export function summarizeTrace(spans: Span[]): TraceSummary {
  const times = spans
    .map(span => (span.started_at === null ? Number.NaN : Date.parse(span.started_at)))
    .filter(time => Number.isFinite(time)) as number[]
  const origin = times.length ? Math.min(...times) : 0
  let totalDurationMs = 0
  let validationTotal = 0
  let validationPassed = 0
  let errorCount = 0
  const metrics: Record<string, number> = {}
  for (const span of spans) {
    const start = offset(span.started_at, origin)
    totalDurationMs = Math.max(totalDurationMs, start + Math.max(0, span.duration_ms))
    if (span.status === 'error') errorCount++
    if (span.kind === 'validation') {
      validationTotal++
      if (span.status === 'ok') validationPassed++
    }
    for (const [key, val] of Object.entries(span.metrics ?? {})) {
      if (typeof val === 'number' && Number.isFinite(val)) {
        metrics[key] = (metrics[key] ?? 0) + val
      }
    }
  }
  return {
    spanCount: spans.length,
    totalDurationMs: Math.round(totalDurationMs),
    validationTotal,
    validationPassed,
    errorCount,
    metrics,
  }
}

export function diffTraceSpans(left: Span[], right: Span[]) {
  const leftSum = summarizeTrace(left)
  const rightSum = summarizeTrace(right)
  const indexSpans = (list: Span[]) => {
    const counts = new Map<string, number>()
    const map = new Map<string, Span>()
    const order: string[] = []
    for (const span of list) {
      const base = `${span.kind}\u0000${span.name}`
      const idx = counts.get(base) ?? 0
      counts.set(base, idx + 1)
      const key = `${base}\u0000${idx}`
      map.set(key, span)
      order.push(key)
    }
    return { map, order }
  }
  const l = indexSpans(left)
  const r = indexSpans(right)
  const keys = [...l.order, ...r.order.filter(k => !l.map.has(k))]
  const rows: SpanDiffRow[] = keys.map(key => {
    const [kind, name] = key.split('\u0000')
    const ls = l.map.get(key)
    const rs = r.map.get(key)
    if (ls && rs) {
      return {
        kind,
        name,
        change: 'matched',
        beforeMs: ls.duration_ms,
        afterMs: rs.duration_ms,
        deltaMs: rs.duration_ms - ls.duration_ms,
        beforeStatus: ls.status,
        afterStatus: rs.status,
        statusChanged: ls.status !== rs.status,
      }
    }
    if (rs) {
      return {
        kind,
        name,
        change: 'added',
        beforeMs: null,
        afterMs: rs.duration_ms,
        deltaMs: rs.duration_ms,
        beforeStatus: null,
        afterStatus: rs.status,
        statusChanged: true,
      }
    }
    return {
      kind,
      name,
      change: 'removed',
      beforeMs: ls!.duration_ms,
      afterMs: null,
      deltaMs: -ls!.duration_ms,
      beforeStatus: ls!.status,
      afterStatus: null,
      statusChanged: true,
    }
  })
  return {
    durationDeltaMs: rightSum.totalDurationMs - leftSum.totalDurationMs,
    rows,
  }
}

function offset(started: string | null, origin: number) {
  const at = started === null ? Number.NaN : Date.parse(started)
  // A span without a usable timestamp still renders, at the axis start, rather
  // than vanishing from a trace that is otherwise complete.
  return Number.isFinite(at) ? Math.max(0, at - origin) : 0
}

/**
 * Turn the flat span list into the nested rows the waterfall walks.
 *
 * Spans arrive in insertion order with a `parent` id, so this walks from the
 * roots down. A span whose parent is missing becomes a root rather than being
 * dropped, because an incomplete trace is still worth reading.
 */
export function buildWaterfall(spans: Span[]): WaterfallData {
  const known = new Set(spans.map(span => span.id))
  const times = spans
    .map(span => (span.started_at === null ? Number.NaN : Date.parse(span.started_at)))
    .filter(time => Number.isFinite(time)) as number[]
  const origin = times.length ? Math.min(...times) : 0

  const childrenOf = new Map<string | null, Span[]>()
  for (const span of spans) {
    const parent = span.parent !== null && known.has(span.parent) ? span.parent : null
    const siblings = childrenOf.get(parent)
    if (siblings) siblings.push(span)
    else childrenOf.set(parent, [span])
  }

  const rows = (parent: string | null): WaterfallDataItem[] =>
    (childrenOf.get(parent) ?? []).map(span => {
      const children = rows(span.id)
      const start = offset(span.started_at, origin)
      // A recorded duration of 0 is a fact about the span, not about its
      // children: a parent still covers the time its children occupy, so its
      // bar spans to the end of the last one. A childless leaf keeps the 2px
      // minimum the bar CSS draws.
      const recorded = Math.max(0, span.duration_ms)
      const extent = children.reduce((end, child) => Math.max(end, child.start + child.duration), 0)
      const item: WaterfallDataItem = {
        value: span.id,
        label: span.name,
        start,
        duration: Math.max(recorded, extent - start),
      }
      if (children.length) item.children = children
      return item
    })

  return rows(null)
}
