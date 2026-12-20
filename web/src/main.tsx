import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import '@ui-sdk/core/web.css'
import './style.css'
import { App } from './App'
import { BoardWorkspace } from './BoardWorkspace'
import { CommandPalette } from './CommandPalette'
import { Icon } from './icons'

function surfaceFromUrl(): string | null | undefined {
  const params = new URLSearchParams(location.search)
  if (params.get('view') === 'design') return params.get('id') ?? ''
  if (params.get('view')) return null
  return undefined
}

function writeSurface(artifact: string | null, boardId?: string) {
  const url = new URL(window.location.href)
  if (artifact === null) {
    url.searchParams.delete('view')
    url.searchParams.delete('id')
    url.searchParams.delete('mode')
    url.searchParams.delete('tab')
    if (boardId) url.searchParams.set('board', boardId)
  } else {
    url.searchParams.set('view', 'design')
    if (artifact) url.searchParams.set('id', artifact)
    else url.searchParams.delete('id')
    url.searchParams.delete('mode')
    url.searchParams.delete('tab')
  }
  window.history.pushState({}, '', url)
}

function Workbench() {
  const [artifact, setArtifact] = useState<string | null>(() => surfaceFromUrl() ?? null)
  const [boardTarget, setBoardTarget] = useState<string>()
  const leaveGuard = useRef<(() => boolean) | null>(null)
  useEffect(() => {
    const sync = () => {
      const next = surfaceFromUrl()
      if (next !== undefined) setArtifact(next)
    }
    window.addEventListener('popstate', sync)
    return () => window.removeEventListener('popstate', sync)
  }, [])
  const canLeave = () => leaveGuard.current ? leaveGuard.current() : true
  const openDesign = (id = '') => {
    if (!canLeave()) return
    writeSurface(id)
    setArtifact(id)
  }
  const openBoard = (boardId?: string) => {
    if (!canLeave()) return
    writeSurface(null, boardId)
    if (boardId) setBoardTarget(boardId)
    setArtifact(null)
  }
  return <div className="workbench-shell">
    <aside className="app-rail" aria-label="Workbench surfaces">
      <span className="app-rail-brand" aria-hidden="true"><i /><i /><i /><i /></span>
      <nav className="app-rail-nav">
        <CommandPalette onOpenLibrary={openDesign} onOpenBoard={openBoard} />
        <button type="button" className="rail-button" aria-label="Open boards"
          aria-current={artifact === null ? 'page' : undefined} onClick={() => openBoard()}>
          <span className="rail-icon" aria-hidden="true"><Icon name="boards" size={19} /></span><small>Boards</small>
        </button>
        <button type="button" className="rail-button" aria-label="Open library"
          aria-current={artifact !== null && artifact !== 'protocol' ? 'page' : undefined}
          onClick={() => openDesign()}>
          <span className="rail-icon" aria-hidden="true"><Icon name="library" size={19} /></span><small>Library</small>
        </button>
        <button type="button" className="rail-button" aria-label="Read research protocol"
          aria-current={artifact === 'protocol' ? 'page' : undefined}
          onClick={() => openDesign('protocol')}>
          <span className="rail-icon" aria-hidden="true"><Icon name="protocol" size={19} /></span><small>Protocol</small>
        </button>
      </nav>
      <a className="rail-link" href="https://github.com/rafifmalikdzaki/spec-workbench"
        target="_blank" rel="noreferrer" aria-label="GitHub repository">
        <span className="rail-icon" aria-hidden="true"><Icon name="external" size={18} /></span><small>GitHub</small>
      </a>
    </aside>
    <div className="workbench-body">
      <div hidden={artifact !== null}>
        <BoardWorkspace onOpenDesign={openDesign} active={artifact === null} focusBoard={boardTarget} />
      </div>
      {artifact !== null && <App initialId={artifact}
        onOpenBoard={() => openBoard()} leaveGuard={leaveGuard}
        onSurfaceSync={id => setArtifact(id ?? '')} />}
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<Workbench />)
