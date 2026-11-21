import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import '@ui-sdk/core/web.css'
import './style.css'
import { App } from './App'
import { BoardWorkspace } from './BoardWorkspace'

function Workbench() {
  const [artifact, setArtifact] = useState<string | null>(() => {
    const params = new URLSearchParams(location.search)
    return params.get('view') === 'design' ? params.get('artifact') ?? 'protocol' : null
  })
  return <>
    <div hidden={artifact !== null}>
      <BoardWorkspace onOpenDesign={id => setArtifact(id ?? 'protocol')} />
    </div>
    {artifact !== null && <App initialId={artifact} onOpenBoard={() => setArtifact(null)} />}
  </>
}

createRoot(document.getElementById('root')!).render(<Workbench />)
