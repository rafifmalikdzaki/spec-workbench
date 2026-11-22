import { useState } from 'react'
import {
  Waterfall,
  WaterfallAxis,
  WaterfallBar,
  WaterfallCell,
  WaterfallColumnHeader,
  WaterfallHeaderRow,
  WaterfallIndicator,
  WaterfallRow,
  WaterfallRowHeader,
  visibleWaterfallRows,
} from '@ui-sdk/react/waterfall'
import { buildWaterfall, summarizeTrace, type Span } from './trace'

const milliseconds = { style: 'unit', unit: 'millisecond', unitDisplay: 'narrow' } as const

/**
 * A trace as a waterfall: one row per span, nested under the span that started
 * it, on one time axis. Selection opens the details beside the bars.
 *
 * The tree, the expansion, the keyboard model and the time axis all come from
 * ui-sdk's Waterfall, so this component only supplies the rows' content and
 * the styling.
 */
export function TraceWaterfall({ spans }: { spans: Span[] }) {
  const [expanded, setExpanded] = useState<string[]>(() => spans.filter(span => span.parent === null).map(span => span.id))
  const [value, setValue] = useState<string | null>(null)
  const items = buildWaterfall(spans)
  const summary = summarizeTrace(spans)
  const rows = visibleWaterfallRows(items, expanded)
  const byId = new Map(spans.map(span => [span.id, span]))
  const selected = value === null ? undefined : byId.get(value)
  const closed = (span: Span) => spans.some(other => other.parent === span.id) && !expanded.includes(span.id)

  if (!items.length) return <p>This trace recorded no spans.</p>

  const metricParts = Object.entries(summary.metrics).map(([k, v]) => `${k}: ${v}`)
  return <>
    <p className="subline trace-summary">
      {[
        `${summary.spanCount} ${summary.spanCount === 1 ? 'span' : 'spans'}`,
        `${summary.totalDurationMs} ms total`,
        summary.validationTotal > 0 ? `${summary.validationPassed}/${summary.validationTotal} validations passed` : '',
        summary.errorCount > 0 ? `${summary.errorCount} ${summary.errorCount === 1 ? 'error' : 'errors'}` : '',
        ...metricParts,
      ].filter(Boolean).join(' · ')}
    </p>
    <Waterfall aria-label="Trace spans" items={items} expanded={expanded} onExpandedChange={setExpanded}
      value={value} onValueChange={setValue} format={milliseconds}
      getBarLabel={(item, { start, duration }) => {
        const span = byId.get(item.value)
        return `${item.label}, ${span?.kind ?? 'span'}, starts at ${start}, takes ${duration}`
      }}>
      <WaterfallHeaderRow>
        <WaterfallColumnHeader>Span</WaterfallColumnHeader>
        <WaterfallColumnHeader>Kind</WaterfallColumnHeader>
        <WaterfallColumnHeader>Status</WaterfallColumnHeader>
        <WaterfallColumnHeader>Time</WaterfallColumnHeader>
        <WaterfallColumnHeader aria-label="Timeline"><WaterfallAxis maxTicks={5} /></WaterfallColumnHeader>
      </WaterfallHeaderRow>
      {rows.map(({ item }) => {
        const span = byId.get(item.value)
        return <WaterfallRow key={item.value} value={item.value} data-status={span?.status}>
          <WaterfallRowHeader>
            {item.children && <WaterfallIndicator aria-label={closed(span!) ? 'Expand' : 'Collapse'} />}
            {item.label}
          </WaterfallRowHeader>
          <WaterfallCell>{span?.kind}</WaterfallCell>
          <WaterfallCell>{span?.status}</WaterfallCell>
          <WaterfallCell>{Math.round(span?.duration_ms ?? 0)} ms</WaterfallCell>
          <WaterfallBar />
        </WaterfallRow>
      })}
    </Waterfall>
    {selected && <section className="trace-detail" aria-label="Span details">
      <h4>{selected.name}</h4>
      <dl>
        <dt>Kind</dt><dd>{selected.kind}</dd>
        <dt>Status</dt><dd>{selected.status}</dd>
        <dt>Duration</dt><dd>{selected.duration_ms} ms</dd>
        <dt>Self time</dt><dd>{selfTime(selected, spans)} ms</dd>
        {selected.error_type && <><dt>Error</dt><dd><code>{selected.error_type}</code></dd></>}
        {Object.entries(selected.metrics ?? {}).map(([k, v]) => <span key={'m:' + k} style={{ display: 'contents' }}>
          <dt>{k}</dt><dd>{v}</dd>
        </span>)}
        {Object.entries(selected.attributes ?? {}).map(([k, v]) => <span key={'a:' + k} style={{ display: 'contents' }}>
          <dt>{k}</dt><dd><code>{v}</code></dd>
        </span>)}
      </dl>
      {selected.links.length > 0 && <p className="trace-links">{selected.links.join(' · ')}</p>}
    </section>}
  </>
}

/** A span's own work: its duration less the time its children already spent. */
export function selfTime(span: Span, spans: Span[]) {
  const children = spans.filter(other => other.parent === span.id)
  return Math.max(0, span.duration_ms - children.reduce((total, child) => total + child.duration_ms, 0))
}
