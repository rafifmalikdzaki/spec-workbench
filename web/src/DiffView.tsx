import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '@ui-sdk/react/button'
import {
  Diff, Hunk, isNormal, markEdits, parseDiff, tokenize,
  type FileData, type HunkData,
} from 'react-diff-view'
import './diff.css'

export type DiffStats = { added: number; removed: number }
export type ViewType = 'unified' | 'split'

// One file's unified diff text, ready to render. Empty when the server sent
// nothing for the path, which is how the History tab has always read it.
export function parseFile(diff: string): FileData | undefined {
  if (!diff.trim()) return undefined
  return parseDiff(diff)[0]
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

  // A changed row takes focus so Next/Previous and a #L anchor can land on it.
  // -1 keeps it out of the Tab order: the diff is read, not tabbed through.
  //
  // react-diff-view puts its anchor id on the row in unified view but on the
  // gutter cells in split view, and repeats it on every row of a hunk. The
  // anchors belong on the changed rows and nowhere else, so they are set here
  // from the numbers each row already shows, in both views alike.
  useEffect(() => {
    for (const cell of root.current?.querySelectorAll<HTMLElement>('td[id]') ?? []) {
      cell.removeAttribute('id')
    }
    for (const row of root.current?.querySelectorAll<HTMLElement>('tr.diff-line') ?? []) {
      if (!row.querySelector('.diff-code-insert, .diff-code-delete')) continue
      const id = rowAnchor(row)
      if (!id) continue
      row.id = id
      row.tabIndex = -1
    }
  }, [file, view])

  // A #L12 in the URL names a line in this diff. The rows may still be arriving
  // (the panel mounts with the request), so focus is retried on the next frames
  // until the row is on the page, then the reader lands on it.
  useEffect(() => {
    const id = decodeURIComponent(window.location.hash.slice(1))
    if (!id || !file) return
    let frame = 0
    let tries = 0
    const place = () => {
      if (focusLine(root.current, id) || ++tries > 30) return
      frame = window.requestAnimationFrame(place)
    }
    place()
    return () => window.cancelAnimationFrame(frame)
  }, [file, view])

  // react-diff-view styles itself from --diff-* custom properties; diff.css
  // maps them to the paper palette rather than importing its colours.
  return <section className="diff-source" ref={root} aria-label="Source changes">
    {file && <Diff
      diffType={file.type}
      hunks={file.hunks}
      viewType={view}
      tokens={tokens}
      hunkClassName="diff-hunk"
      lineClassName="diff-line"
    >
      {list => list.map(hunk => <HunkDisclosure
        key={hunk.content}
        hunk={hunk}
        gap={gapBefore(list, hunk)}
        view={view}
      />)}
    </Diff>}
  </section>
}

export function ChangeStat({ stats }: { stats: DiffStats }) {
  return <span className="diff-stat">
    <span data-diff="added">+{stats.added}</span>
    <span data-diff="removed">−{stats.removed}</span>
  </span>
}

// How many lines between two hunks the diff does not draw. The first hunk's
// gap is what the file has above it.
function gapBefore(hunks: HunkData[], hunk: HunkData) {
  const index = hunks.indexOf(hunk)
  const previous = index > 0 ? hunks[index - 1] : undefined
  const from = previous ? previous.oldStart + previous.oldLines : 1
  return Math.max(0, hunk.oldStart - from)
}

// A hunk can be folded to its header, so a long diff reads as the changed
// regions with the unchanged lines between them named but not drawn. The
// control is a ui-sdk Button in its own table section, because a Collapsible
// root renders a div and a table cannot hold one.
function HunkDisclosure({ hunk, gap, view }: { hunk: HunkData; gap: number; view: ViewType }) {
  const [open, setOpen] = useState(true)
  const changed = hunk.changes.filter(change => !isNormal(change)).length
  const from = hunk.oldStart
  const to = hunk.oldStart + hunk.oldLines - 1
  const columns = view === 'split' ? 4 : 3
  return <>
    {gap > 0 && <tbody className="diff-gap">
      <tr><td colSpan={columns} className="diff-gap-cell">
        {gap} unchanged {gap === 1 ? 'line' : 'lines'} hidden
      </td></tr>
    </tbody>}
    <tbody className="diff-fold">
      <tr><td colSpan={columns} className="diff-fold-cell">
        <Button aria-expanded={open} onClick={() => setOpen(value => !value)}>
          {open ? `Hide lines ${from}–${to}` : `Show lines ${from}–${to} · ${changed} changed`}
        </Button>
      </td></tr>
    </tbody>
    {open && <Hunk hunk={hunk} />}
  </>
}

// The anchor a changed row stands for, read from the numbers in its own
// gutters: the new-file number, or the old one for a row that only removes a
// line. A row whose gutters are empty has nothing to anchor to.
export function rowAnchor(row: HTMLElement): string | undefined {
  const cells = [...row.querySelectorAll<HTMLElement>('td.diff-gutter')]
  const numbers = cells.map(cell => Number(cell.textContent?.trim())).filter(n => n > 0)
  // The last numbered gutter is the new side in both views.
  return numbers.length ? 'L' + numbers[numbers.length - 1] : undefined
}

// The changed row whose id is this anchor, if the diff rendered one. The rows
// are scanned by id rather than selected by selector so an id never needs
// escaping.
export function findRow(root: ParentNode | null, id: string): HTMLElement | undefined {
  return [...(root?.querySelectorAll<HTMLElement>('tr.diff-line[id]') ?? [])]
    .find(row => row.id === id)
}

// Focus a changed row by id, whether the click comes from a control or the page.
export function focusLine(root: ParentNode | null, id: string): boolean {
  const row = findRow(root, id)
  if (!row) return false
  row.scrollIntoView({ block: 'center' })
  row.focus({ preventScroll: true })
  return true
}
