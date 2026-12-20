import { Button } from '@ui-sdk/react/button'
import { Icon } from './icons'
import { SidebarItem, SidebarSection } from './SidebarNavigation'
import type { BoardSummary, Session } from './workspace'

export function BoardSidebar({ boards, boardId, editing, session, onSelect, onCreate }: {
  boards: BoardSummary[]
  boardId: string
  editing: boolean
  session?: Session
  onSelect: (id: string) => void
  onCreate: () => void
}) {
  return <aside className="board-sidebar" aria-label="Board list">
    <div className="sidebar-kicker">Workspace</div>
    {editing && <Button className="board-sidebar-new" aria-label="New board" onClick={onCreate}>
      <Icon name="plus" size={14} />New board
    </Button>}
    <SidebarSection label="Boards" count={boards.length}>
      <nav className="board-sidebar-nav">
        {boards.map(item => <SidebarItem key={item.id}
          icon={item.kind === 'master' ? 'boards' : 'folder'} label={item.title}
          active={item.id === boardId} onAction={() => onSelect(item.id)}
          ariaLabel={`Open board ${item.title}`}
          badge={item.review_status?.status === 'open'}
          trailing={item.revision} title={item.title} />)}
      </nav>
    </SidebarSection>
    <div className="sidebar-foot">SQLite · {session?.board_mode === 'shared' ? 'Shared' : 'Local'} workspace</div>
  </aside>
}
