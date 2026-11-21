import { useEffect, useMemo, useRef } from 'react'
import {
  Diff, Hunk, computeNewLineNumber, computeOldLineNumber, isNormal, markEdits, parseDiff, tokenize,
  type ChangeData, type FileData,
} from 'react-diff-view'
import './diff.css'

export type DiffStats = { added: number; removed: number }
export type ViewType = 'unified' | 'split'

// Anchor for a changed line. The new-file number is what a reviewer means by
// "line 12"; a removed line has no new number, so it anchors to its old one.
export function anchorId(change: ChangeData) {
  const line = change.type === 'delete' ? computeOldLineNumber(change) : computeNewLineNumber(change)
  return line > 0 ? 'L' + line : undefined
}

// One file's unified diff text, ready to render. Empty when the server sent
// nothing for the path, which is how the History tab has always read it.
export function parseFile(diff: string): FileData | undefined {
  if (!diff.trim()) return undefined
  return parseDiff(diff)[0]
}

export function countChanges(file: FileData | undefined) {
  const hunks = file?.hunks ?? []
  return hunks.reduce((count, hunk) => count + hunk.changes.filter(c => !isNormal(c)).length, 0)
}

export function DiffView({ diff, stats, view }: {
  diff: string
  stats?: DiffStats
  view: ViewType
}) {
  const file = useMemo(() => parseFile(diff), [diff])
  // Word-level edits are computed once per diff, not per render: the History
  // tab re-renders whenever the impact digest ticks over.
  const hunks = file?.hunks
  const tokens = useMemo(() => {
    if (!hunks?.length) return null
    try {
      return tokenize(hunks, { enhancers: [markEdits(hunks, { type: 'block' })] })
    } catch {
      // An unparsable diff still renders as plain lines; only the marks are lost.
      return null
    }
  }, [hunks])
  const root = useRef<HTMLElement>(null)

  // A #L12 in the URL names a line in this diff. Once the rows are on the page
  // it is scrolled into view and focused, so a pasted link lands on the change.
  useEffect(() => {
    const hash = window.location.hash
    if (!hash || !file) return
    const id = decodeURIComponent(hash.slice(1))
    const row = root.current?.querySelector<HTMLElement>('tr[id="' + CSS.escape(id) + '"]')
    if (!row) return
    row.scrollIntoView({ block: 'center' })
    row.focus({ preventScroll: true })
  }, [file, view])

  // react-diff-view styles itself from --diff-* custom properties; diff.css
  // maps them to the paper palette rather than importing its colours.
  return <section className="diff-source" ref={root} aria-label="Source changes">
    {file && <Diff
      diffType={file.type}
      hunks={file.hunks}
      viewType={view}
      tokens={tokens}
      generateAnchorID={anchorId}
      hunkClassName="diff-hunk"
      lineClassName="diff-line"
    >
      {hunks => hunks.map(hunk => <Hunk key={hunk.content} hunk={hunk} />)}
    </Diff>}
  </section>
}

export function ChangeStat({ stats }: { stats: DiffStats }) {
  return <span className="diff-stat">
    <span data-diff="added">+{stats.added}</span>
    <span data-diff="removed">−{stats.removed}</span>
  </span>
}

// Focus a changed row by id, whether the click comes from a control or the page.
export function focusLine(id: string) {
  const row = document.getElementById(id)
  if (!row) return false
  row.scrollIntoView({ block: 'center' })
  row.focus({ preventScroll: true })
  return true
}
