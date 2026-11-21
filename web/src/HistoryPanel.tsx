import { useMemo } from 'react'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@ui-sdk/react/collapsible'
import { parseBlame, redactEmails } from './blame'

const day = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
const lineRange = (start: number, end: number) => start === end ? String(start) : start + '–' + end

export function HistoryPanel({ diff, blame, loadError }: {
  diff: string
  blame: string
  loadError: boolean
}) {
  const groups = useMemo(() => parseBlame(blame), [blame])
  const raw = useMemo(() => redactEmails(blame), [blame])
  const empty = !loadError && !blame.trim()
  return <>
    <h2>Source history</h2>
    <h3>Comparison</h3><pre>{diff || 'No source changes in this comparison.'}</pre>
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
