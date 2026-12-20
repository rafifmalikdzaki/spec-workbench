import { useEffect, useRef, useState, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import { Button } from '@ui-sdk/react/button'
import { Dialog, DialogContent, DialogTitle, DialogTrigger, DialogClose } from '@ui-sdk/react/dialog'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { Input } from '@ui-sdk/react/input'
import { OverlayHost } from '@ui-sdk/react/overlays'
import { SegmentedControl, SegmentedControlIndicator, SegmentedControlItem } from '@ui-sdk/react/segmented-control'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@ui-sdk/react/tabs'
import { Textarea } from '@ui-sdk/react/textarea'
import { readDraft, writeDraft } from './drafts'
import { title } from './labels'
import { Icon, type IconName } from './icons'
import { HistoryPanel } from './HistoryPanel'
import type { DiffStats } from './DiffView'
import { Library, clearPreviews, diagramHashes, type Manifest } from './library'
import { TraceWaterfall } from './TraceWaterfall'
import { diffTraceSpans, type Span } from './trace'

type RecordSource = {
  path: string
  kind: string
  source: string
  hash: string
  owner?: string
  checks?: string[]
  decisions?: string[]
}
type Stack = { versions: Record<string, string | string[]>; explicit: {
  name: string; version: string; source: string; processes: string[]
}[] }
type Session = { token: string; head: string; revisions: string[]; manifest: Manifest }
type Finding = {
  target: string
  explanation: string
  citations: { path: string; line: number }[]
  replacement: string | null
  expected: string | null
  check: string
}
type Report = {
  digest: string
  processes: Record<string, string[]>
  checks: Record<string, string[]>
  diagrams: Record<string, string[]>
  unmapped: string[]
  paths: string[]
  stack: Record<string, { before: unknown; after: unknown }>
  proposals: { id: string; impact: string; findings: Finding[]; stale: boolean }[]
  dispositions: Record<string, string>
}
type Trace = { id: string; impact: string; spans: Span[] }
type Evidence = {
  id: string; provider: string; classification: string; status: string; source: string | null
  fetched_at: string; metrics: object; parameters: object; provenance: object; environment: object
}

function EvidenceTable({ title, value }: { title: string; value: object }) {
  const entries = Object.entries(value ?? {})
  if (!entries.length) return null
  return <details className="evidence-table">
    <summary>{title} ({entries.length})</summary>
    <table><thead><tr><th scope="col">Field</th><th scope="col">Value</th></tr></thead>
      <tbody>{entries.map(([key, entry]) => <tr key={key}>
        <th scope="row">{key.replaceAll('_', ' ')}</th>
        <td>{typeof entry === 'object' && entry !== null ? <code>{JSON.stringify(entry)}</code> : String(entry)}</td>
      </tr>)}</tbody>
    </table>
  </details>
}

function ExperimentComparisonMatrix({ runs }: { runs: Evidence[] }) {
  if (runs.length < 2) return null
  const baseline = runs.find(r => /baseline/i.test(r.id))
    ?? [...runs].sort((a, b) => a.fetched_at.localeCompare(b.fetched_at))[0]
  const metricKeys = [...new Set(runs.flatMap(run => Object.keys((run.metrics ?? {}) as Record<string, unknown>)))].sort()
  const paramKeys = [...new Set(runs.flatMap(run => Object.keys((run.parameters ?? {}) as Record<string, unknown>)))].sort()
  return <section className="card" aria-label="Experiment comparison">
    <h3>Experiment comparison ({runs.length} runs)</h3>
    <table>
      <thead>
        <tr>
          <th scope="col">Run</th>
          <th scope="col">Class</th>
          <th scope="col">Provider</th>
          {metricKeys.map(key => <th key={'m:' + key} scope="col" title={key}>{key.replaceAll('_', ' ')}</th>)}
          {paramKeys.map(key => <th key={'p:' + key} scope="col" title={key}>{key.replaceAll('_', ' ')}</th>)}
        </tr>
      </thead>
      <tbody>
        {runs.map(run => {
          const metrics = (run.metrics ?? {}) as Record<string, unknown>
          const baseMetrics = (baseline.metrics ?? {}) as Record<string, unknown>
          const params = (run.parameters ?? {}) as Record<string, unknown>
          const isBase = run === baseline
          return <tr key={run.provider + run.id + run.fetched_at}>
            <th scope="row">{run.id}{isBase ? ' (baseline)' : ''}</th>
            <td>{run.classification}</td>
            <td>{run.provider}</td>
            {metricKeys.map(key => {
              const val = metrics[key]
              const baseVal = baseMetrics[key]
              const delta = !isBase && typeof val === 'number' && typeof baseVal === 'number' ? val - baseVal : null
              return <td key={'m:' + key}>
                {val === undefined ? '—' : String(val)}
                {delta !== null && delta !== 0 ? ` (${delta > 0 ? '+' : ''}${Number(delta.toFixed(4))})` : ''}
              </td>
            })}
            {paramKeys.map(key => <td key={'p:' + key}>{params[key] === undefined ? '—' : String(params[key])}</td>)}
          </tr>
        })}
      </tbody>
    </table>
  </section>
}

async function get<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, options)
  const data = await response.json()
  if (!response.ok) throw new Error(data.error ?? 'Request failed')
  return data
}
const query = (params: Record<string, string>) => new URLSearchParams(params).toString()
const message = (error: unknown) => error instanceof Error ? error.message : 'Request failed'

// Reading room mode. Read hides the source editor and centres the document;
// edit keeps both panes. The URL carries the choice so a reload keeps it.
type ReadingMode = 'read' | 'edit'
const readingMode = (): ReadingMode =>
  new URLSearchParams(window.location.search).get('mode') === 'edit' ? 'edit' : 'read'
function rememberReadingMode(mode: ReadingMode) {
  const url = new URL(window.location.href)
  url.searchParams.set('mode', mode)
  window.history.replaceState(window.history.state, '', url)
}

// The open document rides in the URL beside the mode, so a reload (or a link
// pasted into a review comment) reopens the same page. No id means the library:
// a first-time reader lands on the library, never on a document.
function openId(): string | undefined {
  const id = new URLSearchParams(window.location.search).get('id')
  return id || undefined
}
function rememberOpenId(id: string | undefined) {
  const url = new URL(window.location.href)
  if (id) url.searchParams.set('id', id)
  else url.searchParams.delete('id')
  window.history.replaceState(window.history.state, '', url)
}

let diagramId = 0
let diagramQueue = Promise.resolve()

export function Diagram({ source, nodes = [] }: { source: string; nodes?: string[] }) {
  const [svg, setSvg] = useState('')
  const [error, setError] = useState('')
  const highlighted = nodes.join(' ')
  useEffect(() => {
    let active = true
    setError('')
    setSvg('')
    if (!source.trim()) return
    const timer = window.setTimeout(() => {
      // Each job is appended with its own handlers, so a diagram that fails
      // leaves the queue resolved and cannot stall every later diagram.
      const job: Promise<string> = diagramQueue.then(async (): Promise<string> => {
        // An unmounted diagram still resolves so the queue keeps moving, but it
        // has no svg to hand back.
        if (!active) return ''
        const { default: mermaid } = await import('mermaid')
        mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', theme: 'neutral',
          flowchart: { htmlLabels: false } })
        const markup = source.startsWith('flowchart') && highlighted
          ? source + '\nclass ' + highlighted.split(' ').join(',') + ' impacted\n' +
            'classDef impacted fill:#fdebc5,stroke:#8a4a0c,stroke-width:2px'
          : source
        await mermaid.parse(markup, { suppressErrors: false })
        const rendered = await mermaid.render('draft-' + ++diagramId, markup)
        const svg: string | undefined = rendered?.svg
        if (!svg) throw new Error('Mermaid returned no diagram')
        return svg
      })
      diagramQueue = job.then(() => undefined, () => undefined)
      job.then(
        svg => { if (active) setSvg(svg) },
        err => { if (active) setError(message(err)) },
      )
    }, 220)
    return () => { active = false; window.clearTimeout(timer) }
  }, [source, highlighted])
  if (error) return <p role="alert" className="error">Diagram preview · {error}</p>
  if (!svg) return <div className="diagram-skeleton" role="status" aria-label="Rendering diagram">
    <span className="visually-hidden">Rendering diagram…</span>
  </div>
  return <div className="diagram" dangerouslySetInnerHTML={{ __html: svg }} />
}

function Choice({ label, value, choices, change }: {
  label: string; value: string; choices: string[]; change: (value: string) => void
}) {
  return <Field><FieldLabel>{label}</FieldLabel>
    <Select value={value} onValueChange={value => { if (value) change(value) }} items={choices}>
      <SelectTrigger><SelectValue /></SelectTrigger>
      <SelectContent>{choices.map(choice => <SelectItem key={choice} value={choice}>{choice}</SelectItem>)}</SelectContent>
    </Select>
  </Field>
}

// The reading sidebar is a projection of the same manifest and report as the
// Library. Navigation goes through open(), so unsaved-source guards stay central.
function LibraryNavigation({ manifest, selected, report, open }: {
  manifest?: Manifest
  selected?: string
  report?: Report
  open: (id?: string) => void
}) {
  const processes = Object.keys(manifest?.processes ?? {})
  const diagrams = Object.keys(manifest?.diagrams ?? {})
  const needsReview = (id: string) => (report?.processes[id]?.length ?? 0) > 0 && !report?.dispositions[id]
  return <aside className="reading-sidebar" aria-label="Library navigation">
    <div className="sidebar-kicker">Research library</div>
    <nav className="sidebar-section" aria-label="Reading views">
      <button type="button" className="sidebar-item" aria-label="Library overview"
        aria-current={!selected ? 'page' : undefined} onClick={() => open(undefined)}>
        <span className="sidebar-icon" aria-hidden="true"><Icon name="library" size={15} /></span><span>Overview</span>
      </button>
      <button type="button" className="sidebar-item" aria-label="Open research protocol"
        aria-current={selected === 'protocol' ? 'page' : undefined} onClick={() => open('protocol')}>
        <span className="sidebar-icon" aria-hidden="true"><Icon name="protocol" size={15} /></span><span>Research protocol</span>
      </button>
    </nav>
    <section className="sidebar-section">
      <div className="sidebar-heading"><span>Processes</span><small>{processes.length}</small></div>
      {processes.map(id => <button type="button" key={id} className="sidebar-item"
        aria-label={`Open ${title(id)}`} aria-current={selected === id ? 'page' : undefined}
        onClick={() => open(id)}>
        <span className="sidebar-icon" aria-hidden="true"><Icon name="process" size={13} /></span>
        <span className="sidebar-item-label">{title(id)}</span>
        {needsReview(id) && <i className="sidebar-dot" aria-hidden="true" />}
      </button>)}
    </section>
    <section className="sidebar-section">
      <div className="sidebar-heading"><span>Diagrams</span><small>{diagrams.length}</small></div>
      {diagrams.map(id => <button type="button" key={id} className="sidebar-item"
        aria-label={`Open ${title(id)}`} aria-current={selected === id ? 'page' : undefined}
        onClick={() => open(id)}>
        <span className="sidebar-icon" aria-hidden="true"><Icon name="diagram" size={14} /></span>
        <span className="sidebar-item-label">{title(id)}</span>
      </button>)}
    </section>
    {!manifest && <p className="sidebar-loading">Reading the design manifest…</p>}
  </aside>
}

// The server refuses any other shape (design.VERSION), so the dialog refuses it first.
const VERSION = /^v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$/

function ReviewDialog({ head, revisions, submit }: {
  head?: string; revisions: string[]; submit: (version: string) => Promise<void>
}) {
  const [version, setVersion] = useState('')
  const [open, setOpen] = useState(false)
  const [failure, setFailure] = useState('')
  const tag = 'spec/' + version
  const existing = revisions.includes(tag) ? tag : undefined
  // The server also refuses uncommitted sources or a moved HEAD; a failed submit
  // keeps the dialog open on its message in the page alert.
  const ready = Boolean(head) && VERSION.test(version) && !existing
  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger render={<Button className="checkpoint-trigger" />}>Approve checkpoint</DialogTrigger>
    <DialogContent className="dialog">
      <DialogTitle>Approve the committed snapshot</DialogTitle>
      <p>Approval creates a checkpoint. Committing the design sources and the lock is a
        separate, earlier step.</p>
      <p>Creating it writes an annotated Git tag to the repository; it does not create a
        commit and does not rewrite history. Git cannot re-point a tag afterwards, and removing
        it means deleting and re-creating it by hand.</p>
      <dl className="checkpoint-effect">
        <dt>Checkpoint</dt>
        <dd>{version ? tag : 'Enter a checkpoint version to name it.'}</dd>
        <dt>Approving commit</dt>
        <dd>{head ? <code>{head}</code> : 'No committed design sources and lock to approve.'}</dd>
      </dl>
      <Field><FieldLabel>Checkpoint version</FieldLabel>
        <Input value={version} onValueChange={value => setVersion(value.trim())} placeholder="v0.2.0" />
      </Field>
      {version && !VERSION.test(version) && <p role="status">Use a version such as v0.1.0.</p>}
      {!head && <p className="error" role="alert">No commit to approve. Commit the design sources
        and the lock, then reload.</p>}
      {existing && <p className="error" role="alert">{existing} already pins this commit.</p>}
      {failure && <p className="error" role="alert">{failure}</p>}
      <div className="actions">
        <DialogClose render={<Button />}>Cancel</DialogClose>
        <Button data-agent-confirm={ready ? `Create checkpoint ${version}` : 'Needs a version and a commit'}
          disabled={!ready} onClick={() => {
            setFailure('')
            void submit(version).then(() => setOpen(false)).catch(err => setFailure(message(err)))
          }}>{ready ? `Create checkpoint ${version}` : 'Create checkpoint'}</Button>
      </div>
    </DialogContent>
  </Dialog>
}

export function App({ initialId, onOpenBoard }: {
  initialId?: string
  onOpenBoard?: () => void
} = {}) {
  const [session, setSession] = useState<Session>()
  const [id, setId] = useState<string | undefined>(initialId ?? openId)
  const [base, setBase] = useState('HEAD')
  const [at, setAt] = useState('Working tree')
  const [record, setRecord] = useState<RecordSource>()
  const [draft, setDraft] = useState('')
  const [report, setReport] = useState<Report>()
  // A #L12 link names a line in the History tab's diff, so the hash opens that
  // tab; without it the reading room still lands on the document.
  const [tab, setTab] = useState(() => /^#L\d+$/.test(window.location.hash) ? 'history' : 'design')
  const [diff, setDiff] = useState('')
  const [diffStats, setDiffStats] = useState<DiffStats>()
  const [blame, setBlame] = useState('')
  const [blameFailed, setBlameFailed] = useState(false)
  const [stack, setStack] = useState<Stack>()
  const [trace, setTrace] = useState<Trace>()
  const [traces, setTraces] = useState<Trace[]>([])
  const [evidence, setEvidence] = useState<Evidence[]>([])
  const [disposition, setDisposition] = useState('')
  const [reason, setReason] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [mode, setMode] = useState<ReadingMode>(readingMode)
  // A new manifest can point a diagram at different nodes; the cached SVG then
  // belongs to the old metadata, so the whole preview cache is dropped instead
  // of proving key by key which entries survived.
  const manifestKey = JSON.stringify(session?.manifest?.diagrams ?? {})
  useEffect(() => { clearPreviews() }, [manifestKey])
  const historical = at !== 'Working tree'
  const unsaved = !!record && draft !== record.source
  const sourceKey = 'source-draft:' + (id ?? '')
  const restored = !!record && !historical && unsaved && readDraft<string>(sourceKey) === draft
  useEffect(() => {
    if (!record || historical) return
    writeDraft(sourceKey, unsaved ? draft : undefined)
  }, [draft, record, id, historical, unsaved])

  const [saving, setSaving] = useState(false)
  useEffect(() => {
    get<Session>('/api/session').then(next => { setError(''); setSession(next) }).catch(err => setError(message(err)))
  }, [refresh])
  useEffect(() => {
    if (!id) return
    let active = true
    setRecord(undefined)
    get<RecordSource>('/api/source?' + query(historical ? { id, at } : { id })).then(next => {
      if (!active) return
      setRecord(next)
      const saved = historical ? undefined : readDraft<string>(sourceKey)
      setDraft(saved !== undefined && saved !== next.source ? saved : next.source)
    }).catch(err => { if (active) setError(message(err)) })
    return () => { active = false }
  }, [id, at, historical, refresh])
  useEffect(() => {
    let active = true
    if (!session || tab === 'impact' || tab === 'history') return
    const params = query(historical ? { from: base, to: at } : { from: base })
    get<Report>('/api/status?' + params).then(result => {
      if (active) setReport(result)
    }).catch(err => { if (active) setError(message(err)) })
    return () => { active = false }
  }, [session, base, at, historical, refresh, tab])
  useEffect(() => {
    let active = true
    if (!session || tab !== 'impact') return
    const params = query(historical ? { from: base, to: at } : { from: base })
    const update = () => get<Report>('/api/status?' + params).then(result => {
      if (active) setReport(result)
    }).catch(err => { if (active) setError(message(err)) })
    let timer: number | undefined
    const stop = () => {
      if (timer !== undefined) window.clearInterval(timer)
      timer = undefined
    }
    const start = () => {
      stop()
      if (document.hidden) return
      void update()
      timer = window.setInterval(update, 3000)
    }
    const visibility = () => document.hidden ? stop() : start()
    start()
    document.addEventListener('visibilitychange', visibility)
    return () => {
      active = false
      stop()
      document.removeEventListener('visibilitychange', visibility)
    }
  }, [session, base, at, historical, refresh, tab])
  useEffect(() => {
    if (tab === 'stack') get<Stack>('/api/stack' + (historical ? '?' + query({ at }) : ''))
      .then(setStack).catch(err => setError(message(err)))
    if (tab === 'traces') get<Trace[]>('/api/traces').then(setTraces).catch(err => setError(message(err)))
    if (tab === 'evidence') get<Evidence[]>('/api/evidence').then(setEvidence).catch(err => setError(message(err)))
    if (tab === 'history') {
      const params = query(historical ? { id: id ?? '', from: base, to: at } : { id: id ?? '', from: base })
      setBlameFailed(false)
      // The previous document's counts must not sit beside the new one's
      // heading while its own request is still in flight.
      setDiffStats(undefined)
      get<{ diff?: string; stats?: DiffStats }>('/api/history?' + params)
        .then(data => {
          setDiff(data.diff || '')
          setDiffStats(data.stats)
        }).catch(err => setError(message(err)))
      get<{ blame: string }>('/api/blame?' + query({ id: id ?? '', at: historical ? at : 'HEAD' }))
        .then(data => { setBlame(data.blame ?? ''); setBlameFailed(false) })
        .catch(err => { setBlame(''); setBlameFailed(true); setError(message(err)) })
    }
  }, [tab, base, at, id, historical, report?.digest])

  function changeSource(change: () => void) {
    if (unsaved) { setError('Save the draft or use Discard draft before switching sources.'); return }
    setError(''); change()
  }
  async function post<T>(path: string, body: object) {
    setError(''); setNotice('')
    try {
      return await get<T>(path, { method: 'POST', headers: {
        'Content-Type': 'application/json', 'X-Workbench-Token': session!.token,
      }, body: JSON.stringify(body) })
    } catch (err) {
      setError(message(err))
      throw err
    }
  }
  async function save() {
    if (!record || saving) return
    setSaving(true)
    try {
      const next = await post<{ hash: string }>('/api/source', { id, source: draft, expected: record.hash })
      setRecord({ ...record, hash: next.hash, source: draft })
      writeDraft(sourceKey, undefined)
      clearPreviews()
      setNotice('Source saved.')
    } finally {
      setSaving(false)
    }
  }
  function selectTab(next: string) { setTab(next); setError('') }
  function chooseMode(next: string | null) {
    if (next !== 'read' && next !== 'edit') return
    setMode(next); rememberReadingMode(next); setError('')
  }

  // Opening a card and closing the library both write the URL first, so the
  // back control, a reload, and a pasted link agree on which page is open.
  // The card most recently opened keeps the one accent edge on the library,
  // for this visit. It is cleared when the page loads on the library.
  const [lastOpened, setLastOpened] = useState<string>()
  function open(next: string | undefined) {
    if (next) setLastOpened(next)
    changeSource(() => { setId(next); setTab('design'); setAt('Working tree'); rememberOpenId(next) })
  }
  const previews = diagramHashes(session?.manifest)
  // The pipeline's export confirm is a `confirm()` overlay, and the overlay host
  // that renders it is mounted once, here, for the whole reading room.
  const navigation = <LibraryNavigation manifest={session?.manifest} selected={id} report={report} open={open} />
  if (!id) return <div className="reading-shell">
    {navigation}
    <div className="reading-main">
      {error && <p className="error" role="alert">{error}{' '}
        <Button onClick={() => { setError(''); setRefresh(value => value + 1) }}>Retry</Button></p>}
      <Library manifest={session?.manifest} previews={previews} report={report} selected={lastOpened}
        onOpen={open} onOpenBoard={onOpenBoard} token={session?.token} />
    </div>
    <OverlayHost />
  </div>

  return <div className="reading-shell">
    {navigation}
    <div className="reading-main">
      <div className="layout">
    <main>
      <header className="header">
        <div className="header-document">
          <div className="header-crumbs">
            <Button className="library-back" onClick={() => open(undefined)}>← Library</Button>
            <span className="header-sep" aria-hidden="true">/</span>
            <div className="eyebrow">Research workspace</div>
          </div>
          <div>
            <h1>{id === 'protocol' ? 'Research protocol' : title(id)}</h1>
            {record && <p className="subline">
              <span className="doc-path">{record.path}</span>
              {record.owner && <span className="doc-owner">Owner {record.owner}</span>}
            </p>}
          </div>
        </div>
        <div className="revision-controls">
          <Choice label="Compare from" value={base} choices={['HEAD', ...(session?.revisions ?? [])]} change={setBase} />
          <Choice label="View revision" value={at} choices={['Working tree', 'HEAD', ...(session?.revisions ?? [])]}
            change={value => changeSource(() => setAt(value))} />
          <ReviewDialog head={session?.head} revisions={session?.revisions ?? []} submit={async version => {
            await post('/api/checkpoint', { version, commit: session!.head })
            setRefresh(value => value + 1); setNotice('Checkpoint created.')
          }} />
        </div>
      </header>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <Tabs value={tab} onValueChange={value => { if (value) selectTab(value) }}>
        <TabsList aria-label="Review views" className="tabs-list">
          {([
            ['Design', 'design'], ['Impact', 'impact'], ['History', 'history'],
            ['Stack', 'stack'], ['Evidence', 'evidence'], ['Traces', 'traces'],
          ] as [string, IconName][]).map(([name, icon]) =>
            <TabsTab key={name} value={name.toLowerCase()}><Icon name={icon} size={15} />{name}</TabsTab>)}
        </TabsList>
        <TabsPanel value="design">
          <div className="reading-controls" data-mode={mode}>
            <SegmentedControl aria-label="Reading mode" value={mode} onValueChange={chooseMode}>
              <SegmentedControlIndicator />
              <SegmentedControlItem value="read">Read</SegmentedControlItem>
              <SegmentedControlItem value="edit">Edit</SegmentedControlItem>
            </SegmentedControl>
            {unsaved && <span className="muted">Unsaved draft</span>}
          </div>
          {record && <div className={'design-grid'} data-mode={mode}>
            {mode === 'edit' && <section aria-label="Source editor">
              <Field><FieldLabel>{historical ? 'Historical source' : 'Design source'}</FieldLabel>
                <Textarea value={draft} onValueChange={setDraft} readOnly={historical} rows={18} />
              </Field>
              {!historical && <div className="actions">
                <Button disabled={!unsaved || saving} data-agent-confirm="Save the registered design source"
                  onClick={() => void save().catch(() => {})}>{saving ? 'Saving…' : 'Save source'}</Button>
                <Button disabled={!unsaved} onClick={() => {
                  setDraft(record.source); writeDraft(sourceKey, undefined); setRefresh(value => value + 1)
                }}>Discard draft</Button>
                {restored && <span className="draft-note" role="status">Unsaved edits restored after reload.</span>}
              </div>}
            </section>}
            <section aria-label="Design preview">
              <p className="preview-label">{record.kind === 'process' || record.kind === 'protocol' ? 'Document' : 'Diagram preview'}</p>
              {record.kind === 'process' || record.kind === 'protocol'
                ? <Document source={draft} />
                : <Diagram source={draft} nodes={report?.diagrams[id]} />}
              {record.checks?.length ? <><h3 className="checks-title">Acceptance checks</h3><List rows={record.checks} /></> : null}
            </section>
          </div>}
        </TabsPanel>
        <TabsPanel value="impact">
          <h2>Design impact</h2>
          {report && <>
            <div className="impact-summary">
              <span><b>{Object.keys(report.processes).length}</b> affected</span>
              <span><b>{report.unmapped.length}</b> unmapped</span>
              <span className="impact-digest">Impact <code>{report.digest.slice(0, 16)}</code></span>
            </div>
            {Object.keys(report.processes).length === 0 && !report.unmapped.length && <p>No research impact detected.</p>}
            <div className="impact-grid">
              {Object.entries(report.processes).map(([key, reasons]) => <section className="card impact-card" key={key}>
                <div className="impact-card-head">
                  <div>
                    <h3>{title(key)}</h3>
                    <p className="impact-owner">Owner {session?.manifest?.processes[key]?.owner}</p>
                  </div>
                  <span className="impact-state" data-recorded={report.dispositions[key] ? true : undefined}>
                    {report.dispositions[key] ? 'Disposition recorded' : 'Needs disposition'}
                  </span>
                </div>
                <span className="impact-label">Reasons</span>
                <List rows={reasons} />
                {!!report.checks[key]?.length && <>
                  <span className="impact-label">Checks</span>
                  <List rows={report.checks[key]} />
                </>}
                {report.dispositions[key] && <p className="impact-disposition">{report.dispositions[key]}</p>}
                {!historical && <Button onClick={() => { setDisposition(key); setReason('') }}>Record disposition for {title(key)}</Button>}
              </section>)}
              {!!report.unmapped.length && <section className="card impact-card">
                <div className="impact-card-head"><h3>Unmapped changes</h3></div>
                <span className="impact-label">Paths</span>
                <List rows={report.unmapped} />
                {report.dispositions.unmapped && <p className="impact-disposition">{report.dispositions.unmapped}</p>}
                {!historical && <Button onClick={() => { setDisposition('unmapped'); setReason('') }}>Record disposition for unmapped changes</Button>}
              </section>}
            </div>
            {disposition && !historical && <section className="card disposition-form">
              <Field><FieldLabel>Disposition for {title(disposition)}</FieldLabel>
                <Textarea value={reason} onValueChange={setReason} />
              </Field>
              <Button data-primary disabled={!reason.trim()} onClick={() => void post('/api/disposition', {
                process: disposition, reason, from: base, expected: report.digest,
              }).then(() => { setDisposition(''); setRefresh(value => value + 1); setNotice('Disposition recorded.') }).catch(() => {})}>Save disposition</Button>
            </section>}
            {!!Object.keys(report.stack).length && <section className="card"><h3>Tech stack changes</h3>
              <dl className="stack-change">{Object.entries(report.stack).map(([key, value]) => <div key={key}>
                <dt>{key}</dt><dd>{JSON.stringify(value.before)} → {JSON.stringify(value.after)}</dd>
              </div>)}</dl>
            </section>}
            <h3 className="panel-section-title">Agent proposals</h3>
            {!report.proposals.length && <p>Use the research-design skill to bring an agent proposal into this review.</p>}
            {report.proposals.flatMap((proposal, group) => proposal.findings.map((finding, index) => {
              const diagram = session?.manifest?.diagrams[finding.target]
              return <section className="card proposal-card" key={group + ':' + index}>
                <h4>{title(finding.target)} {proposal.stale && <small className="stale-tag">Stale</small>}</h4>
                <p>{finding.explanation}</p>
                <List rows={finding.citations.map(citation => citation.path + ':' + citation.line)} />
                <p>Check · {finding.check}</p>
                {finding.replacement && <div className="design-grid proposal-grid">
                  <ProposalCurrent id={finding.target} at={historical ? at : ''} diagram={!!diagram} />
                  <section><p className="preview-label">Proposed</p>{diagram ? <Diagram source={finding.replacement} /> : <Document source={finding.replacement} />}</section>
                </div>}
                {!proposal.stale && !historical && finding.replacement && <Button data-agent-confirm="Apply proposed source edit"
                  disabled={!!unsaved} onClick={() => void post('/api/proposal/apply', {
                    from: base, proposal: proposal.id, index,
                  }).then(() => { setNotice('Proposed edit saved.'); setRefresh(value => value + 1) }).catch(() => {})}>Apply edit to {title(finding.target)}</Button>}
              </section>
            }))}
          </>}
        </TabsPanel>
        <TabsPanel value="history">
          <HistoryPanel comparison={{ diff, stats: diffStats }} blame={blame} loadError={blameFailed} />
        </TabsPanel>
        <TabsPanel value="stack">
          <h2>Tech stack</h2>
          {stack && <>
            {stack.explicit.map(item => <section className="card" key={item.name}>
              <h3>{item.name} · {item.version}</h3><p>{item.source}</p><List rows={item.processes.map(title)} />
            </section>)}
            <details><summary>Declared and resolved dependencies</summary>
              <table><thead><tr><th scope="col">Source and dependency</th><th scope="col">Version</th></tr></thead>
                <tbody>{Object.entries(stack.versions).map(([key, value]) =>
                  <tr key={key}><th scope="row">{key}</th><td>{String(value)}</td></tr>)}</tbody>
              </table>
            </details>
          </>}
        </TabsPanel>
        <TabsPanel value="evidence">
          <h2>Run evidence</h2>
          {!evidence.length && <p>No run evidence imported.</p>}
          <ExperimentComparisonMatrix runs={evidence} />
          {evidence.map(run => <section key={run.provider + run.id + run.fetched_at} className="card">
            <h3>{run.source ? <a href={run.source}>{run.id}</a> : run.id}</h3>
            <p>{run.provider} · {run.classification} · {run.status}</p>
            <EvidenceTable title="Metrics" value={run.metrics} />
            <EvidenceTable title="Parameters" value={run.parameters} />
            <EvidenceTable title="Provenance" value={run.provenance} />
            <EvidenceTable title="Environment" value={run.environment} />
            <details><summary>Raw record</summary>
              <pre>{JSON.stringify({ metrics: run.metrics, parameters: run.parameters, provenance: run.provenance, environment: run.environment }, null, 2)}</pre>
            </details>
          </section>)}
        </TabsPanel>
        <TabsPanel value="traces">
          <h2>Agent traces</h2>
          {!traces.length && <p>No traces recorded.</p>}
          <div className="actions">
            {traces.map(item => <Button key={item.id} aria-pressed={trace?.id === item.id} onClick={() => setTrace(item)}>
              Open trace {item.id.slice(0, 8)}
            </Button>)}
          </div>
          {trace && <section><h3>Trace {trace.id.slice(0, 8)}</h3>
            <p>Impact <code>{trace.impact}</code>{report?.digest !== trace.impact && ' · historical input'}</p>
            <TraceWaterfall spans={trace.spans} />
            {traces.length > 1 && (() => {
              const other = traces.find(candidate => candidate.id !== trace.id)
              if (!other) return null
              const diff = diffTraceSpans(other.spans, trace.spans)
              return <section className="card" aria-label="Trace comparison">
                <h4>Comparison vs. {other.id.slice(0, 8)} ({diff.durationDeltaMs >= 0 ? `+${diff.durationDeltaMs}` : diff.durationDeltaMs} ms)</h4>
                <table>
                  <thead>
                    <tr><th scope="col">Span</th><th scope="col">Kind</th><th scope="col">Change</th><th scope="col">Before</th><th scope="col">After</th><th scope="col">Delta</th></tr>
                  </thead>
                  <tbody>
                    {diff.rows.map((row, idx) => <tr key={row.name + ':' + idx}>
                      <th scope="row">{row.name}</th>
                      <td>{row.kind}</td>
                      <td>{row.change}</td>
                      <td>{row.beforeMs === null ? '—' : `${row.beforeMs} ms`}</td>
                      <td>{row.afterMs === null ? '—' : `${row.afterMs} ms`}</td>
                      <td>{row.deltaMs >= 0 ? `+${row.deltaMs} ms` : `${row.deltaMs} ms`}</td>
                    </tr>)}
                  </tbody>
                </table>
              </section>
            })()}
          </section>}
        </TabsPanel>
      </Tabs>
    </main>
      </div>
    </div>
  </div>
}

function List({ rows }: { rows: string[] }) {
  return <ul>{rows.map(row => <li key={row}>{row}</li>)}</ul>
}

function Document({ source }: { source: string }) {
  // The page h1 already names the record, so the mirrored title renders at h2
  // and every heading in the source lands one level lower.
  return <DocumentScroll><Markdown components={{
    h1: ({ children }) => <h2>{children}</h2>,
    h2: ({ children }) => <h3>{children}</h3>,
    h3: ({ children }) => <h4>{children}</h4>,
    h4: ({ children }) => <h5>{children}</h5>,
    h5: ({ children }) => <h6>{children}</h6>,
    h6: ({ children }) => <h6>{children}</h6>,
  }}>{source}</Markdown></DocumentScroll>
}

// The reading region owns its scroll and keeps a visible track, so a reader can
// see that the document continues below the fold.
function DocumentScroll({ children }: { children: ReactNode }) {
  const region = useRef<HTMLDivElement>(null)
  const [more, setMore] = useState(false)
  useEffect(() => {
    const element = region.current
    if (!element) return
    const measure = () => setMore(element.scrollHeight - element.clientHeight - element.scrollTop > 8)
    measure()
    let frame = 0
    const schedule = () => { frame = window.requestAnimationFrame(measure) }
    element.addEventListener('scroll', measure, { passive: true })
    // jsdom has no ResizeObserver; the scroll listener and first pass still measure there.
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(schedule) : null
    observer?.observe(element)
    schedule()
    return () => { window.cancelAnimationFrame(frame); element.removeEventListener('scroll', measure); observer?.disconnect() }
  }, [children])
  return <div className="document-reading" ref={region} data-more={more}
    tabIndex={0} aria-label="Document"><div className="document">{children}</div></div>
}

function ProposalCurrent({ id, at, diagram }: { id: string; at: string; diagram: boolean }) {
  const [source, setSource] = useState('')
  useEffect(() => {
    let active = true
    get<RecordSource>('/api/source?' + query(at ? { id, at } : { id }))
      .then(result => { if (active) setSource(result.source) })
      .catch(() => { if (active) setSource('') })
    return () => { active = false }
  }, [id, at])
  return <section><h3>Current</h3>{source ? (diagram ? <Diagram source={source} /> : <Document source={source} />) : <p>Source unavailable.</p>}</section>
}

