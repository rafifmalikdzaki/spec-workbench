import { useEffect, useMemo, useState } from 'react'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@ui-sdk/react/collapsible'
import {
  SegmentedControl, SegmentedControlIndicator, SegmentedControlItem,
} from '@ui-sdk/react/segmented-control'
import { parseBlame, redactEmails } from './blame'
import { ChangeStat, DiffView, countChanges, parseFile, type DiffStats, type ViewType } from './DiffView'

const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
const lineRange = (start: number, end: number) => start === end ? String(start) : start + '–' + end

// The reading room renders one document's history, so the comparison is the
// one diff the server sent for that path. Its stats come from the same call.
export type Comparison = { diff: string; stats?: DiffStats }

// Split or unified rides in the URL beside the mode, so a reload keeps the
// layout the reader chose. Unified is the default when the URL says nothing.
export const diffView = (): ViewType =>
  new URLSearchParams(window.location.search).get('diff') === 'split' ? 'split' : 'unified'
function rememberDiffView(view: ViewType) {
  const url = new URL(window.location.href)
  url.searchParams.set('diff', view)
  window.history.replaceState(window.history.state, '', url)
}

export function HistoryPanel({ comparison, blame, loadError }: {
  comparison: Comparison
  blame: string
  loadError: boolean
}) {
  const groups = useMemo(() => parseBlame(blame), [blame])
  const raw = useMemo(() => redactEmails(blame), [blame])
  const empty = !loadError && !blame.trim()
  return <>
    <h2>Source history</h2>
    <h3>Comparison</h3>
    <ComparisonView comparison={comparison} />
    <h3>Git blame</h3>
    {loadError && <p>The blame for this revision could not be read, so no author or date is shown.</p>}
    {empty && <p>This source has no committed line yet. Nothing here has an author or a date until the design sources are committed, so there is no attribution to show.</p>}
    {!!groups.length && <table className="blame">
      <caption className="visually-hidden">Committed lines by author</caption>
      <thead><tr><th scope="col">Lines</th><th scope="col">Commit</th><th scope="col">Author</th><th scope="col">Date</th></tr></thead>
      <tbody>{groups.map(group => <tr key={group.commit + ':' + group.lines[0].start}>
        <th scope="row">{lineRange(group.lines[0].start, group.lines[group.lines.length - 1].end)}</th>
        <td><code>{group.commit.slice(0, 7)}</code></td>
        <td>{group.author}</td>
        <td>{group.time ? day.format(new Date(group.time * 1000)) : 'Date not recorded'}</td>
      </tr>)}</tbody>
    </table>}
    {!!blame.trim() && <Collapsible className="raw-blame">
      <CollapsibleTrigger>Raw git blame</CollapsibleTrigger>
      <CollapsiblePanel><pre>{raw}</pre></CollapsiblePanel>
    </Collapsible>}
  </>
}

function ComparisonView({ comparison }: { comparison: Comparison }) {
  const [view, setView] = useState<ViewType>(diffView)
  // The diff text is the empty state the History tab has always shown, and it
  // is not a diff: parseFile returns nothing for it, so nothing is rendered.
  const file = useMemo(() => parseFile(comparison.diff), [comparison.diff])
  const changes = countChanges(file)
  const hunks = file?.hunks.length ?? 0

  // Reloading with ?diff=split is the stored choice, so read it again when the
  // comparison changes rather than trusting the first render's value.
  useEffect(() => {
    setView(diffView())
  }, [comparison.diff])

  function choose(next: string | null) {
    if (next !== 'split' && next !== 'unified') return
    setView(next)
    rememberDiffView(next)
  }
  if (!file) return <pre>{comparison.diff || 'No source changes in this comparison.'}</pre>

  return <>
    <div className="reading-controls">
      <SegmentedControl aria-label="Diff layout" value={view} onValueChange={choose}>
        <SegmentedControlIndicator />
        <SegmentedControlItem value="unified">Unified</SegmentedControlItem>
        <SegmentedControlItem value="split">Split</SegmentedControlItem>
      </SegmentedControl>
      {comparison.stats && <ChangeStat stats={comparison.stats} />}
      <span className="diff-summary">{`${hunks} ${hunks === 1 ? 'hunk' : 'hunks'} · ${changes} changed ${changes === 1 ? 'line' : 'lines'}`}</span>
    </div>
    <DiffView diff={comparison.diff} stats={comparison.stats} view={view} />
  </>
}

