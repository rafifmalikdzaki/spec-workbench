import { title } from './labels'
import { SidebarItem, SidebarSection } from './SidebarNavigation'
import type { Manifest } from './library'

export type LibraryNavigationReport = {
  processes: Record<string, string[]>
  dispositions: Record<string, string>
}

export function LibraryNavigation({ manifest, selected, report, open }: {
  manifest?: Manifest
  selected?: string
  report?: LibraryNavigationReport
  open: (id?: string) => void
}) {
  const processes = Object.keys(manifest?.processes ?? {})
  const diagrams = Object.keys(manifest?.diagrams ?? {})
  const needsReview = (id: string) =>
    (report?.processes[id]?.length ?? 0) > 0 && !report?.dispositions[id]
  return <aside className="reading-sidebar" aria-label="Library navigation">
    <div className="sidebar-kicker">Research library</div>
    <nav className="sidebar-section" aria-label="Reading views">
      <SidebarItem icon="library" label="Overview" active={!selected} onAction={() => open(undefined)}
        ariaLabel="Library overview" />
      <SidebarItem icon="protocol" label="Research protocol" active={selected === 'protocol'}
        onAction={() => open('protocol')} ariaLabel="Open research protocol" />
    </nav>
    <SidebarSection label="Processes" count={processes.length}>
      {processes.map(id => <SidebarItem key={id} icon="process" iconSize={13} label={title(id)}
        active={selected === id} onAction={() => open(id)} ariaLabel={`Open ${title(id)}`}
        badge={needsReview(id)} />)}
    </SidebarSection>
    <SidebarSection label="Diagrams" count={diagrams.length}>
      {diagrams.map(id => <SidebarItem key={id} icon="diagram" iconSize={14} label={title(id)}
        active={selected === id} onAction={() => open(id)} ariaLabel={`Open ${title(id)}`} />)}
    </SidebarSection>
    {!manifest && <p className="sidebar-loading">Reading the design manifest…</p>}
  </aside>
}
