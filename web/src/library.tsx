import { memo, useEffect, useRef, useState } from 'react'
import { Button } from '@ui-sdk/react/button'
import { Input } from '@ui-sdk/react/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
import { title } from './labels'
import { Icon } from './icons'
import { Mosaic } from './Mosaic'
import { Diagram } from './App'
import { Pipeline } from './Pipeline'
import './library.css'

// One reader's landing page: the manifest as cards, the protocol first. The
// documents themselves are unchanged; this view only chooses which one opens.

export type Process = {
  owner: string
  backup?: string
  depends_on?: string[]
  decisions?: string[]
  checks?: string[]
  code?: string[]
  diagrams?: string[]
  path: string
}
export type DiagramMeta = { kind: string; nodes?: string[]; path: string }
export type Manifest = { processes: Record<string, Process>; diagrams: Record<string, DiagramMeta> }

export const capital = title

// Diagram cards key their preview cache on the manifest record for the day:
// its path, kind, and nodes. Metadata that changes re-renders the card, and
// the cache is dropped so the new source renders; the 3s status poll changes
// nothing here because it never touches the manifest.
export const diagramHashes = (manifest?: Manifest) => Object.fromEntries(
  Object.entries(manifest?.diagrams ?? {}).map(([id, record]) => [id, JSON.stringify(record)]))

// The SVG a diagram lands as, keyed `id:hash`, so a card that scrolls back into
// view mounts instantly and a changed source renders again.
export type Cached = { source: string; svg: string }
const cache = new Map<string, Cached>()
export const previewCache = cache
export function clearPreviews() { cache.clear() }

// Lazy thumbnails mount on intersection so eleven cards do not queue eleven
// Mermaid renders at load; the root margin starts the work just before the card
// scrolls into view.
function nearViewport(node: HTMLElement): Promise<boolean> {
  // jsdom has no IntersectionObserver and no layout, so no callback would ever
  // arrive; an element that measures nothing is treated as on screen.
  const rect = node.getBoundingClientRect()
  if (typeof IntersectionObserver !== 'function' || (!rect.width && !rect.height)) return Promise.resolve(true)
  return new Promise<boolean>(resolve => {
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { observer.disconnect(); resolve(true) }
    }, { rootMargin: '200px' })
    observer.observe(node)
  })
}

function useNearViewport<T extends HTMLElement>() {
  const [near, setNear] = useState(false)
  const ref = useRef<T>(null)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    let active = true
    void nearViewport(node).then((value: boolean) => { if (active) setNear(value) })
    return () => { active = false }
  }, [])
  return [ref, near] as const
}

// A card renders the shared Diagram once its source arrives and it is near the
// viewport. Diagram itself draws the skeleton while rendering and the error if
// parsing fails, so the card needs no state machine of its own: a cached svg is
// the only shortcut, and a failed fetch shows the neutral placeholder.
const Thumbnail = memo(function Thumbnail({ id, hash }: { id: string; hash: string }) {
  const key = id + ':' + hash
  const [box, near] = useNearViewport<HTMLDivElement>()
  const [source, setSource] = useState('')
  const [failed, setFailed] = useState(false)
  const [painted, setPainted] = useState(false)
  const cached = cache.get(key)
  useEffect(() => {
    if (!near || cache.has(key)) return
    let active = true
    fetch('/api/source?' + new URLSearchParams({ id }).toString())
      .then(async response => {
        const data = await response.json() as { source?: string }
        if (!response.ok || typeof data.source !== 'string') throw new Error('Source unavailable')
        if (active) setSource(data.source)
      })
      .catch(() => { if (active) setFailed(true) })
    return () => { active = false }
  }, [key, near])
  // Cache the rendered svg once, so scrolling away and back never re-renders
  // Mermaid. The watcher stops at the first painted answer and also records
  // that this card has painted, so its state reads `ready` rather than
  // `rendering` once the diagram is on screen.
  useEffect(() => {
    if (!source || !box.current) return
    let active = true
    const read = () => {
      if (box.current?.querySelector('.error')) {
        active = false
        setFailed(true)
        return true
      }
      const svg = box.current?.querySelector('.diagram')?.innerHTML
      if (!svg || !active) return false
      active = false
      if (!cache.has(key)) cache.set(key, { source, svg })
      setPainted(true)
      return true
    }
    if (read()) return
    const observer = new MutationObserver(() => {
      if (read()) observer.disconnect()
    })
    observer.observe(box.current, { childList: true, subtree: true })
    return () => { active = false; observer.disconnect() }
  }, [source, key, box])
  if (failed) return <div className="thumb" ref={box} data-state="unavailable"><span className="thumb-unavailable">Preview unavailable</span></div>
  if (cached) return <div className="thumb" ref={box} data-state="ready">
    <div className="diagram" role="img" aria-label={capital(id)} dangerouslySetInnerHTML={{ __html: cached.svg }} />
  </div>
  return <div className="thumb" ref={box} data-state={painted ? 'ready' : source ? 'rendering' : 'loading'}>
    {source ? <Diagram source={source} nodes={[]} /> : <div className="diagram-skeleton" aria-hidden="true" />}
  </div>
})

function Counts({ process }: { process: Process }) {
  const count = (values?: string[]) => values?.length ?? 0
  return <span className="library-counts">{[['decision', count(process.decisions)], ['diagram', count(process.diagrams)],
    ['code path', count(process.code)], ['check', count(process.checks)]]
    .map(([label, value]) => `${value} ${label}${value === 1 ? '' : 's'}`).join(' · ')}</span>
}

export function ProcessCard({ id, process, affected, review, selected, open }: {
  id: string; process: Process; affected?: number; review: boolean; selected: boolean; open: () => void
}) {
  const depends = process.depends_on ?? []
  const shown = depends.slice(0, 2)
  const extra = depends.length - shown.length
  const name = capital(id)
  return <button type="button" data-library-card={id} className="library-card library-process" onClick={open}
    data-selected={selected || undefined} data-affected={affected ? affected : undefined}
    aria-current={selected ? 'true' : undefined} aria-label={name}
    title={[name, process.path, ...(depends.length ? ['Depends on ' + depends.map(capital).join(', ')] : [])].join('\n')}>
    <span className="library-title">{name}</span>
    <span className="library-owner">{process.owner}</span>
    <span className="library-depends">
      {shown.length
        ? <>{shown.map(key => <i key={key}>{capital(key)}</i>)}{extra > 0 && <i>+{extra}</i>}</>
        : <em>No dependencies</em>}
    </span>
    <Counts process={process} />
    <span className="library-foot">
      <span className="library-path" title={process.path}>{process.path}</span>
      {affected ? <span className="library-affected">
        <i aria-hidden="true" />{affected} {affected === 1 ? 'change' : 'changes'}
        {review && <b className="library-badge">Review needed</b>}
      </span> : null}
    </span>
  </button>
}

export function DiagramCard({ id, diagram, hash, selected, open }: {
  id: string; diagram: DiagramMeta; hash: string; selected: boolean; open: () => void
}) {
  const name = capital(id)
  return <button type="button" data-library-card={id} className="library-card library-diagram" onClick={open}
    data-selected={selected || undefined} aria-current={selected ? 'true' : undefined} aria-label={name}
    title={[name, diagram.path].join('\n')}>
    <Thumbnail id={id} hash={hash} />
    <span className="library-diagram-footer">
      <span className="library-title">{name}</span>
      <span className="library-kind">{diagram.kind}</span>
      <span className="library-nodes">{diagram.nodes?.length ?? 0} nodes</span>
    </span>
  </button>
}

const kinds = (manifest?: Manifest) => [...new Set(Object.values(manifest?.diagrams ?? {}).map(diagram => diagram.kind))]

function matches(text: string, query: string) { return text.toLowerCase().includes(query) }

// One select, one option list: the trigger label and the menu are written from
// the same array, so the two cannot drift apart.
function Filter({ label, value, options, onChange }: {
  label: string; value: string; options: { value: string; label: string }[]; onChange: (value: string) => void
}) {
  return <Select value={value} items={options} onValueChange={next => { if (next) onChange(next) }}>
    <SelectTrigger aria-label={label}><SelectValue /></SelectTrigger>
    <SelectContent>{options.map(option => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
  </Select>
}

// Search and filters run over the manifest already in memory: no request, no
// debounce, and the count beside the field is the number of cards below it.
export function Library({ manifest, previews, report, selected, onOpen, onOpenBoard, token }: {
  manifest?: Manifest
  previews?: Record<string, string>
  report?: { processes: Record<string, string[]>; dispositions: Record<string, string> }
  selected?: string
  onOpen: (id: string) => void
  onOpenBoard?: () => void
  token?: string
}) {
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<'all' | 'affected' | 'review'>('all')
  const [kind, setKind] = useState('all')
  const search = query.trim().toLowerCase()
  const processes = Object.entries(manifest?.processes ?? {})
  const diagrams = Object.entries(manifest?.diagrams ?? {})
  const affected = (id: string) => report?.processes[id]?.length ?? 0
  const needsReview = (id: string) => affected(id) > 0 && !report?.dispositions[id]
  const shownProcesses = processes.filter(([id, process]) => {
    if (status === 'affected' && !affected(id)) return false
    if (status === 'review' && !needsReview(id)) return false
    if (!search) return true
    return matches(id, search) || matches(process.owner, search) || matches(process.path, search) ||
      (process.decisions ?? []).some(decision => matches(decision, search))
  })
  const shownDiagrams = diagrams.filter(([id, diagram]) => {
    // The status filters read the report, which covers processes only.
    if (status !== 'all') return false
    if (kind !== 'all' && diagram.kind !== kind) return false
    if (!search) return true
    return matches(id, search) || matches(diagram.path, search) || matches(diagram.kind, search)
  })
  const total = shownProcesses.length + shownDiagrams.length
  const filtered = !!search || status !== 'all' || kind !== 'all'
  const reset = () => { setQuery(''); setStatus('all'); setKind('all') }
  const showSection = (id: string) => {
    setQuery('')
    setStatus('all')
    setKind('all')
    window.setTimeout(() => document.getElementById(id)?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }), 0)
  }
  const diagramKinds = kinds(manifest)
  const affectedCount = processes.filter(([id]) => affected(id) > 0).length
  const reviewCount = processes.filter(([id]) => needsReview(id)).length

  return <div className="library">
    <header className="library-bar">
      <div className="library-brand">
        <span className="brand">Spec Workbench</span>
        <span className="library-crumb" aria-hidden="true">/</span>
        <span className="library-subtitle">Research library</span>
      </div>
      {onOpenBoard && <Button className="library-board" onClick={onOpenBoard}>Back to boards</Button>}
    </header>
    <main className="library-main">
      {manifest && <section className="library-overview-section">
        <div className="library-hero">
          <div className="library-hero-copy">
            <span className="library-hero-kicker">Research workspace</span>
            <h1 className="library-overview-title">Library overview</h1>
            <p>Read the protocol, trace the process map, and see what needs attention before opening a document.</p>
          </div>
          <div className="library-hero-mosaic" aria-hidden="true"><Mosaic /></div>
        </div>
        <div className="library-overview" aria-label="Repository overview">
          <button type="button" className="library-stat" onClick={() => showSection('library-processes')}
            title="Show all processes" aria-label={`${processes.length} processes`}>
            <span className="library-stat-icon" aria-hidden="true"><Icon name="protocol" size={16} /></span>
            <b>{processes.length}</b> processes
          </button>
          <button type="button" className="library-stat" onClick={() => showSection('library-diagrams')}
            title="Show all diagrams" aria-label={`${diagrams.length} diagrams`}>
            <span className="library-stat-icon" aria-hidden="true"><Icon name="diagram" size={16} /></span>
            <b>{diagrams.length}</b> diagrams
          </button>
          <button type="button" className="library-stat" data-state={affectedCount ? 'attention' : undefined}
            aria-pressed={status === 'affected'} title="Filter processes to affected"
            aria-label={`${affectedCount} affected`}
            onClick={() => setStatus(current => current === 'affected' ? 'all' : 'affected')}>
            <span className="library-stat-icon" aria-hidden="true"><Icon name="impact" size={16} /></span>
            <b>{affectedCount}</b> affected
          </button>
          <button type="button" className="library-stat" data-state={reviewCount ? 'attention' : undefined}
            aria-pressed={status === 'review'} title="Filter processes needing review"
            aria-label={`${reviewCount} need review`}
            onClick={() => setStatus(current => current === 'review' ? 'all' : 'review')}>
            <span className="library-stat-icon" aria-hidden="true"><Icon name="review" size={16} /></span>
            <b>{reviewCount}</b> need review
          </button>
        </div>
      </section>}
      <div className="library-filters">
        <div className="library-search-wrap">
          <span className="library-search-icon" aria-hidden="true"><Icon name="search" size={15} /></span>
          <Input className="library-search" type="search" aria-label="Search the library" placeholder="Search processes and diagrams"
            value={query} onValueChange={value => setQuery(value)} />
        </div>
        <Filter label="Status" value={status} onChange={value => setStatus(value as typeof status)}
          options={[{ value: 'all', label: 'All' }, { value: 'affected', label: 'Affected' }, { value: 'review', label: 'Review needed' }]} />
        <Filter label="Diagram kind" value={kind} onChange={setKind}
          options={[{ value: 'all', label: 'All kinds' }, ...diagramKinds.map(value => ({ value, label: capital(value) + ' diagrams' }))]} />
        <output className="library-result" aria-live="polite">{total} {total === 1 ? 'result' : 'results'}</output>
      </div>
      <button type="button" className="library-protocol" onClick={() => onOpen('protocol')} aria-label="Research protocol"
        data-selected={selected === 'protocol' || undefined}>
        <span className="library-eyebrow">Read this first</span>
        <strong>Research protocol</strong>
        <span className="library-protocol-desc">How a study is designed, reviewed, and approved in this repository.</span>
        <span className="library-protocol-arrow" aria-hidden="true"><Icon name="arrowRight" size={16} /></span>
      </button>
      {/* Read-only flow of the same manifest, between the protocol and the
          grid. It draws every process whatever the filters show below it: it
          is the repository's picture, not the search result's. */}
      {processes.length > 0 && <Pipeline processes={Object.fromEntries(processes)} affected={affected}
        needsReview={needsReview} selected={selected} open={onOpen} token={token} />}
      {/* Before the manifest arrives there is nothing to filter, so the grid
          says so rather than claiming the repository is empty. */}
      {!manifest && <div className="library-empty" role="status">
        <strong>Loading the library…</strong>
        <p>Reading the design manifest.</p>
      </div>}
      {manifest && total === 0 && <div className="library-empty">
        <strong>No matches</strong>
        <p>No process or diagram matches these filters.</p>
        {filtered && <Button onClick={reset}>Clear filters</Button>}
      </div>}
      {shownProcesses.length > 0 && <section className="library-section" aria-labelledby="library-processes">
        <div className="library-section-head">
          <h2 id="library-processes">Processes</h2>
          <span className="library-section-count">{shownProcesses.length} {shownProcesses.length === 1 ? 'process' : 'processes'}</span>
        </div>
        <div className="library-grid library-grid-process">
          {shownProcesses.map(([id, process]) => <ProcessCard key={id} id={id} process={process}
            affected={affected(id)} review={needsReview(id)} selected={selected === id} open={() => onOpen(id)} />)}
        </div>
      </section>}
      {shownDiagrams.length > 0 && <section className="library-section" aria-labelledby="library-diagrams">
        <div className="library-section-head">
          <h2 id="library-diagrams">Diagrams</h2>
          <span className="library-section-count">{shownDiagrams.length} {shownDiagrams.length === 1 ? 'diagram' : 'diagrams'}</span>
        </div>
        <div className="library-grid library-grid-diagram">
          {shownDiagrams.map(([id, diagram]) => <DiagramCard key={id} id={id} diagram={diagram}
            hash={previews?.[id] ?? ''} selected={selected === id} open={() => onOpen(id)} />)}
        </div>
      </section>}
    </main>
  </div>
}
