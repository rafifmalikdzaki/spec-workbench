// The pipeline: one node per process, one edge per `depends_on` entry, rows by
// depth. It is read-only: pressing a node opens the process, exactly as its card
// does, and export is the one write, behind its own confirm.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Button } from '@ui-sdk/react/button'
import { confirm } from '@ui-sdk/react/alert-dialog'
import { NODE_HEIGHT, ROW_GAP, affectedSubgraph, criticalPath, estimatedWidth, flowchart, layout, place, type DependsProcess } from './pipeline'
import './pipeline.css'

export const EXPORT_PATH = 'docs/design/pipeline.mmd'

// The graph mounts at every width; jsdom measures nothing, so the first guess is
// a desktop panel rather than zero.
const FALLBACK_WIDTH = 1104
const MIN_PANEL_WIDTH = 200
// A node is its name plus 32px. The "Review needed" badge is 93px wide, so a box
// under 120px + 95px cannot hold both the shortest title and the badge.
const BADGE_MIN_WIDTH = 215

type ExportStatus = { state: 'idle' } | { state: 'saving' } | { state: 'saved'; hash: string }
  | { state: 'conflict'; current: string | null } | { state: 'failed'; text: string }

// The node positions need a pixel width, because a row wraps at the edge and the
// SVG is drawn in the same pixels. CSS alone cannot tell the script where the
// row broke, so the panel is measured once and on every resize.
function usePanelWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(FALLBACK_WIDTH)
  useLayoutEffect(() => {
    const node = ref.current
    if (!node) return
    const measure = () => {
      const style = getComputedStyle(node)
      const inset = (parseFloat(style.paddingLeft) || 0) + (parseFloat(style.paddingRight) || 0)
      const next = Math.floor(node.clientWidth - inset)
      if (next > 0) setWidth(Math.max(MIN_PANEL_WIDTH, next))
    }
    measure()
    if (typeof ResizeObserver !== 'function') return
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

function PipelineGraph({ graph, placed, height, width, selected, open }: {
  graph: ReturnType<typeof layout>
  placed: ReturnType<typeof place>['placed']
  height: number
  width: number
  selected?: string
  open: (id: string) => void
}) {
  const top = (band: number) => band * (NODE_HEIGHT + ROW_GAP)
  const centerTop = (id: string) => {
    const at = placed.get(id)
    return at ? { x: at.x + at.width / 2, y: top(at.band), band: at.band } : undefined
  }
  const centerBottom = (id: string) => {
    const at = placed.get(id)
    return at ? { x: at.x + at.width / 2, y: top(at.band) + NODE_HEIGHT, band: at.band } : undefined
  }
  return <div className="pipeline-canvas" data-width={width} style={{ height }}>
    <svg className="pipeline-edges" width={width} height={height} aria-hidden="true">
      {graph.edges.map(edge => {
        const childAt = placed.get(edge.from)
        const depAt = placed.get(edge.to)
        if (!childAt || !depAt) return null
        const downward = depAt.band < childAt.band && !edge.cycle
        const start = downward ? centerBottom(edge.to)! : centerBottom(edge.from)!
        const end = downward ? centerTop(edge.from)! : centerTop(edge.to)!
        const multiBand = downward && childAt.band - depAt.band > 1
        const reach = Math.max(ROW_GAP / 2, Math.abs(end.y - start.y) / 2)
        const c1Y = multiBand ? end.y - ROW_GAP * 0.75 : start.y + reach
        const c2Y = multiBand ? end.y - ROW_GAP * 0.75 : end.y - reach
        const d = `M ${start.x} ${start.y} C ${start.x} ${c1Y} ${end.x} ${c2Y} ${end.x} ${end.y}`
        return <path key={edge.from + '>' + edge.to} d={d} className="pipeline-edge"
          data-cycle={edge.cycle || undefined} data-from={edge.from} data-to={edge.to} />
      })}
    </svg>
    {graph.rows.flatMap(({ row, nodes }) => nodes.map(node => {
      const at = placed.get(node.id)
      if (!at) return null
      // The title carries the full name, so a label clipped at 240px is readable
      // by hovering it, and the state is named rather than left to the colour.
      // The box pads 14 and its border adds 2, so the 32px a width adds is 16
      // inside for the label and the badge: a badge fits where the name leaves
      // 95px or more, and the name gets the rest. A badge on a narrow box would
      // leave the name two characters wide, so it becomes a single letter there.
      const state = [node.affected ? 'Affected' : '', node.review ? 'Review needed' : ''].filter(Boolean)
      return <button key={node.id} type="button" className="pipeline-node" data-pipeline-node={node.id}
        data-row={row} data-affected={node.affected || undefined} data-review={node.review || undefined}
        data-badge={node.review ? (at.width >= BADGE_MIN_WIDTH ? 'full' : 'short') : undefined}
        data-selected={selected === node.id || undefined} aria-current={selected === node.id ? 'true' : undefined}
        title={[node.label, ...state].join(' · ')}
        style={{ top: top(at.band), left: at.x, width: at.width }}
        onClick={() => open(node.id)}>
        <span className="pipeline-label">{node.label}</span>
        {node.review && (at.width >= BADGE_MIN_WIDTH
          ? <span className="pipeline-badge">Review needed</span>
          : <b className="pipeline-badge-short" aria-hidden="true">!</b>)}
      </button>
    }))}
  </div>
}

export function Pipeline({ processes, affected, needsReview, selected, open, token }: {
  processes: Record<string, DependsProcess>
  affected: (id: string) => number
  needsReview: (id: string) => boolean
  selected?: string
  open: (id: string) => void
  token?: string
}) {
  const [panel, width] = usePanelWidth<HTMLDivElement>()
  const [status, setStatus] = useState<ExportStatus>({ state: 'idle' })
  const [onlyAffected, setOnlyAffected] = useState(false)
  // The hash of the export file as this page last read or wrote it, and the
  // `expected` on the next request. Null means the file did not exist.
  const [current, setCurrent] = useState<string | null>(null)
  const ids = Object.keys(processes)
  const affectedCount = ids.filter(id => affected(id) > 0).length
  const activeProcesses = useMemo(
    () => (onlyAffected && affectedCount > 0 ? affectedSubgraph(processes, id => affected(id) > 0) : processes),
    [processes, onlyAffected, affectedCount],
  )
  const dependencies = Object.values(processes).reduce((sum, process) => sum + (process.depends_on ?? []).length, 0)
  const crit = useMemo(() => criticalPath(activeProcesses), [activeProcesses])

  // The parent hands the report in as fresh closures each render; the graph only
  // depends on the manifest and on the state of each node, so a status poll that
  // marks a node ochre does not move it. The key below is what makes a poll
  // redraw the state without re-laying out on every unrelated render.
  const report = useRef({ affected, needsReview })
  report.current = { affected, needsReview }
  const stateKey = ids.map(id => `${id}:${affected(id)}:${needsReview(id) ? 1 : 0}`).join(',')
  const graph = useMemo(() => layout(activeProcesses, id => ({
    affected: report.current.affected(id), review: report.current.needsReview(id),
  })), [activeProcesses, stateKey])
  const { placed, height } = useMemo(() => place(graph, width, estimatedWidth), [graph, width])

  // The export file lives outside the manifest (design.yaml registers documents,
  // not exports), so its hash comes from the export route's own probe. Anything
  // it cannot answer, an unreachable route included, means "not read": the first
  // export then carries `expected: null`, which the server accepts when the file
  // is absent and refuses as a conflict when it is not.
  useEffect(() => {
    let active = true
    fetch('/api/pipeline/export')
      .then(async response => {
        const data = await response.json() as { hash?: string | null }
        if (active && response.ok) setCurrent(data.hash ?? null)
      })
      .catch(() => {})
    return () => { active = false }
  }, [])

  async function probeExport() {
    const response = await fetch('/api/pipeline/export')
    const data = await response.json() as { hash?: string | null }
    if (!response.ok) throw new Error('Could not refresh the export state')
    setCurrent(data.hash ?? null)
    setStatus({ state: 'idle' })
  }

  async function exportPipeline() {
    const text = flowchart(processes)
    const yes = await confirm({
      title: `Write ${EXPORT_PATH}?`,
      description: `This replaces ${EXPORT_PATH} with a Mermaid flowchart of the manifest: ${ids.length} nodes, one per process, and ${dependencies} ${dependencies === 1 ? 'arrow' : 'arrows'}, one per dependency, with cycle arrows dashed. It is a repository write; the Library and the pipeline themselves never change.`,
      confirmLabel: 'Export pipeline', cancelLabel: 'Cancel',
    })
    if (!yes) return
    setStatus({ state: 'saving' })
    try {
      const response = await fetch('/api/pipeline/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Workbench-Token': token ?? '' },
        body: JSON.stringify({ mermaid: text, expected: current }),
      })
      const data = await response.json() as { hash?: string; current?: string | null; error?: string }
      if (response.status === 409) {
        // Shown, not retried: the page's picture of the file is stale, and the
        // file on disk is the newer one.
        setStatus({ state: 'conflict', current: data.current ?? null })
        return
      }
      if (!response.ok || !data.hash) throw new Error(data.error ?? 'Export failed')
      setCurrent(data.hash)
      setStatus({ state: 'saved', hash: data.hash })
    } catch (error) {
      setStatus({ state: 'failed', text: error instanceof Error ? error.message : 'Export failed' })
    }
  }

  return <section className="library-section pipeline" aria-labelledby="library-pipeline">
    <div className="pipeline-header">
      <h2 id="library-pipeline">Pipeline</h2>
      <p className="pipeline-summary">
        {ids.length} {ids.length === 1 ? 'process' : 'processes'} · {dependencies} {dependencies === 1 ? 'dependency' : 'dependencies'}
        {crit.length > 1 ? ` · ${crit.length}-stage critical path` : ''}
      </p>
      <div className="pipeline-actions">
        {affectedCount > 0 && affectedCount < ids.length && (
          <Button aria-pressed={onlyAffected} onClick={() => setOnlyAffected(v => !v)}>
            {onlyAffected ? 'Show full DAG' : 'Affected subgraph'}
          </Button>
        )}
        <Button className="pipeline-export" disabled={status.state === 'saving'}
          onClick={() => { void exportPipeline() }}>
          {status.state === 'saving' ? 'Exporting…' : 'Export pipeline'}
        </Button>
      </div>
    </div>
    {status.state === 'conflict' && <p role="alert" className="pipeline-error">
      {EXPORT_PATH} changed since this page read it{status.current ? ` (now ${status.current.slice(0, 12)}…)` : ''}.
      The file was not touched.{' '}
      <Button onClick={() => { void probeExport().catch(error => setStatus({ state: 'failed', text: error instanceof Error ? error.message : 'Refresh failed' })) }}>Reload export state</Button>
    </p>}
    {status.state === 'failed' && <p role="alert" className="pipeline-error">{status.text}</p>}
    {status.state === 'saved' && <p role="status" className="pipeline-notice">
      Wrote {EXPORT_PATH} · {status.hash.slice(0, 12)}…
    </p>}
    <div className="pipeline-panel" ref={panel}>
      {ids.length
        ? <PipelineGraph graph={graph} placed={placed} height={height} width={width}
          selected={selected} open={open} />
        : <p className="pipeline-empty">No processes are declared.</p>}
    </div>
  </section>
}
