import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import '@ui-sdk/core/web.css'
import './style.css'
import { App } from './App'
import { BoardWorkspace } from './BoardWorkspace'

function surfaceFromUrl(): string | null | undefined {
  const params = new URLSearchParams(location.search)
  if (params.get('view') === 'design') return params.get('id') ?? ''
  if (params.get('view')) return null
  return undefined
}

function writeSurface(artifact: string | null) {
  const url = new URL(window.location.href)
  if (artifact === null) {
    url.searchParams.delete('view')
    url.searchParams.delete('id')
    url.searchParams.delete('mode')
    url.searchParams.delete('tab')
  } else {
    url.searchParams.set('view', 'design')
    if (artifact) url.searchParams.set('id', artifact)
    else url.searchParams.delete('id')
    url.searchParams.delete('mode')
  }
  window.history.pushState({}, '', url)
}

function Workbench() {
  const [artifact, setArtifact] = useState<string | null>(() => surfaceFromUrl() ?? null)
  useEffect(() => {
    const sync = () => {
      const next = surfaceFromUrl()
      if (next !== undefined) setArtifact(next)
    }
    window.addEventListener('popstate', sync)
    return () => window.removeEventListener('popstate', sync)
  }, [])
  const openDesign = (id = '') => {
    writeSurface(id)
    setArtifact(id)
  }
  const openBoard = () => {
    writeSurface(null)
    setArtifact(null)
  }
  return <>
    <div hidden={artifact !== null}>
      <BoardWorkspace onOpenDesign={openDesign} active={artifact === null} />
    </div>
    {artifact !== null && (artifact ? <App key={artifact} initialId={artifact} onOpenBoard={openBoard} />
      : <App onOpenBoard={openBoard} />)}
  </>
}

createRoot(document.getElementById('root')!).render(<Workbench />)
