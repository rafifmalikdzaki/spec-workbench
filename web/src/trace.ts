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
