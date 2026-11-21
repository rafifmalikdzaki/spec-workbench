import { memo, useEffect, useRef, useState } from 'react'
import { Button } from '@ui-sdk/react/button'
import { Input } from '@ui-sdk/react/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@ui-sdk/react/select'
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

export const capital = (value: string) => value.charAt(0).toUpperCase() + value.slice(1)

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

// A card renders the shared Diagram only once it is near the viewport and has
// a source the cache does not already hold. Invalid Mermaid, a failed import or
// a missing source leaves a neutral placeholder: the error text belongs to the
// document, never to the grid.
type PreviewState = { state: 'loading' } | { state: 'ready' } | { state: 'unavailable' }

const Thumbnail = memo(function Thumbnail({ id, hash }: { id: string; hash: string }) {
  const key = id + ':' + hash
  const [box, near] = useNearViewport<HTMLDivElement>()
  const [source, setSource] = useState('')
  const [error, setError] = useState(false)
  const cached = cache.get(key)
  const [preview, setPreview] = useState<PreviewState>(() => cached ? { state: 'ready' } : { state: 'loading' })
  useEffect(() => {
    if (!near) return
    if (cache.has(key)) return
    let active = true
    setError(false)
    fetch('/api/source?' + new URLSearchParams({ id }).toString())
      .then(async response => {
        const data = await response.json() as { source?: string }
        if (!response.ok || typeof data.source !== 'string') throw new Error('Source unavailable')
        if (active) setSource(data.source)
      })
      .catch(() => { if (active) { setError(true); setPreview({ state: 'unavailable' }) } })
    return () => { active = false }
  }, [key, near])
  useEffect(() => {
    if (!source || cache.has(key)) return
    let active = true
    // Diagram answers in its own markup; this watcher stops at the first answer,
    // so a later poll cannot flip a card that already rendered.
    const inspect = () => {
      if (!active || !box.current) return
      const element = box.current.querySelector('.diagram')
      if (element?.innerHTML) {
        active = false
        cache.set(key, { source, svg: element.innerHTML })
        setPreview({ state: 'ready' })
        return
      }
      if (box.current.querySelector('[role="alert"]')) { active = false; setPreview({ state: 'unavailable' }) }
    }
    const observer = typeof MutationObserver === 'function' && box.current
      ? new MutationObserver(inspect) : null
    if (box.current) observer?.observe(box.current, { childList: true, subtree: true })
    return () => { active = false; observer?.disconnect() }
  }, [source, key])
  const state = error ? 'unavailable' : preview.state
  return <div className="thumb" ref={box} data-state={state}>
    {state === 'ready'
      ? cached && cached.source === source
        ? <div className="diagram" role="img" aria-label={capital(id)} dangerouslySetInnerHTML={{ __html: cached.svg }} />
        : <Diagram source={source} nodes={[]} />
      : state === 'loading'
        ? <div className="diagram-skeleton" aria-hidden="true" />
        : <span className="thumb-unavailable">Preview unavailable</span>}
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
  const diagramKinds = kinds(manifest)

  return <div className="library">
    <header className="library-bar">
      <span className="brand">Spec Workbench</span>
      {onOpenBoard && <Button className="library-board" onClick={onOpenBoard}>Back to boards</Button>}
    </header>
    <div className="library-filters">
      <Input className="library-search" type="search" aria-label="Search the library" placeholder="Search processes and diagrams"
        value={query} onValueChange={value => setQuery(value)} />
      <Select value={status} items={[
        { value: 'all', label: 'All' }, { value: 'affected', label: 'Affected' }, { value: 'review', label: 'Review needed' }]}
        onValueChange={value => { if (value) setStatus(value as typeof status) }}>
        <SelectTrigger aria-label="Status"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value="all">All</SelectItem>
          <SelectItem value="affected">Affected</SelectItem>
          <SelectItem value="review">Review needed</SelectItem>
        </SelectContent>
      </Select>
      <Select value={kind} items={[{ value: 'all', label: 'All kinds' },
        ...diagramKinds.map(value => ({ value, label: capital(value) + ' diagrams' }))]}
        onValueChange={value => { if (value) setKind(value) }}>
        <SelectTrigger aria-label="Diagram kind"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectItem value="all">All kinds</SelectItem>
          {diagramKinds.map(value => <SelectItem key={value} value={value}>{capital(value)} diagrams</SelectItem>)}
        </SelectContent>
      </Select>
      <output className="library-result" aria-live="polite">{total} {total === 1 ? 'result' : 'results'}</output>    </div>
    <main className="library-main">
      <button type="button" className="library-protocol" onClick={() => onOpen('protocol')} aria-label="Research protocol"
        data-selected={selected === 'protocol' || undefined}>
        <span className="library-eyebrow">Read this first</span>
        <strong>Research protocol</strong>
        <span>How a study is designed, reviewed, and approved in this repository.</span>
      </button>
      {/* Read-only flow of the same manifest, between the protocol and the
          grid. It draws every process whatever the filters show below it: it
          is the repository's picture, not the search result's. */}
      {processes.length > 0 && <Pipeline processes={Object.fromEntries(processes)} affected={affected}
        needsReview={needsReview} selected={selected} open={onOpen} token={token} />}
      {total === 0 && <div className="library-empty">
        <strong>No matches</strong>
        <p>No process or diagram matches these filters.</p>
        {filtered && <Button onClick={reset}>Clear filters</Button>}
      </div>}
      {shownProcesses.length > 0 && <section className="library-section" aria-labelledby="library-processes">
        <h2 id="library-processes">Processes</h2>
        <div className="library-grid library-grid-process">
          {shownProcesses.map(([id, process]) => <ProcessCard key={id} id={id} process={process}
            affected={affected(id)} review={needsReview(id)} selected={selected === id} open={() => onOpen(id)} />)}
        </div>
      </section>}
      {shownDiagrams.length > 0 && <section className="library-section" aria-labelledby="library-diagrams">
        <h2 id="library-diagrams">Diagrams</h2>
        <div className="library-grid library-grid-diagram">
          {shownDiagrams.map(([id, diagram]) => <DiagramCard key={id} id={id} diagram={diagram}
            hash={previews?.[id] ?? ''} selected={selected === id} open={() => onOpen(id)} />)}
        </div>
      </section>}
    </main>
  </div>
}
