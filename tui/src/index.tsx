import { createCliRenderer } from '@opentui/core'
import { createRoot, useKeyboard } from '@opentui/react'
import { useEffect, useState } from 'react'
import { impactLines, type Impact } from './report'

const endpoint = process.env.SPEC_WORKBENCH_URL ?? 'http://127.0.0.1:8790'
const base = new URLSearchParams({ from: process.argv[2] ?? 'HEAD' })

type Context = { impact: Impact; diffs: Record<string, string> }

function App({ quit }: { quit: () => void }) {
  const [report, setReport] = useState<Context>()
  const [error, setError] = useState('')
  const [view, setView] = useState<'impact' | 'diff'>('impact')
  const [offset, setOffset] = useState(0)
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    fetch(endpoint + '/api/context?' + base, { signal: controller.signal }).then(async response => {
      const result = await response.json()
      if (!response.ok) throw new Error(result.error ?? 'Unable to open report')
      setReport(result); setError('')
    }).catch(err => { if (!controller.signal.aborted) setError(err.message) })
    return () => controller.abort()
  }, [refresh])
  const lines = !report ? [] : view === 'impact' ? impactLines(report.impact)
    : Object.values(report.diffs).join('\n').split('\n')
  useKeyboard(key => {
    if (key.name === 'q') quit()
    if (key.name === 'i') { setView('impact'); setOffset(0) }
    if (key.name === 'd') { setView('diff'); setOffset(0) }
    if (key.name === 'r') setRefresh(value => value + 1)
    if (key.name === 'down') setOffset(value => Math.min(value + 1, Math.max(0, lines.length - 1)))
    if (key.name === 'up') setOffset(value => Math.max(0, value - 1))
  })
  return <box flexDirection="column" padding={1}>
    <text fg="#a8d3b9">Spec Workbench · {view} · {base.get('from')}</text>
    <text>i Impact · d Diff · r Refresh · ↑ ↓ Scroll · q Quit</text>
    {error && <text fg="#ffab93">{error}</text>}
    {lines.slice(offset, offset + 20).map((line, index) => <text key={offset + index}>{line}</text>)}
  </box>
}

const renderer = await createCliRenderer({ exitOnCtrlC: true })
createRoot(renderer).render(<App quit={() => renderer.destroy()} />)
