import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import '@ui-sdk/core/web.css'
import './style.css'
import { App } from './App'
import { BoardWorkspace } from './BoardWorkspace'

// `view=design` with no `id` is the library; the id rides in the URL once a
// card opens (App keeps it current), so reload and Back land where the reader was.
function Workbench() {
  const [artifact, setArtifact] = useState<string | null>(() =>
    new URLSearchParams(location.search).get('view') === 'design' ? '' : null)
  return <>
    <div hidden={artifact !== null}>
      <BoardWorkspace onOpenDesign={id => setArtifact(id ?? '')} />
    </div>
    {artifact !== null && (artifact ? <App initialId={artifact} onOpenBoard={() => setArtifact(null)} />
      : <App onOpenBoard={() => setArtifact(null)} />)}
  </>
}

createRoot(document.getElementById('root')!).render(<Workbench />)
