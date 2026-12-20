import { useEffect, useState } from 'react'
import {
  Command, CommandEmpty, CommandGroup, CommandGroupLabel, CommandInput, CommandItem, CommandItemIcon,
  CommandList, CommandShortcut,
} from '@ui-sdk/react/command'
import { Dialog, DialogContent, DialogTitle, DialogTrigger } from '@ui-sdk/react/dialog'
import { title } from './labels'
import { Icon } from './icons'
import type { BoardSummary } from './workspace'
import type { Manifest } from './library'

type Props = {
  onOpenLibrary: (id?: string) => void
  onOpenBoard: (id?: string) => void
}

export function CommandPalette({ onOpenLibrary, onOpenBoard }: Props) {
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [manifest, setManifest] = useState<Manifest>()
  const [boards, setBoards] = useState<BoardSummary[]>([])

  useEffect(() => {
    if (!open) return
    let active = true
    setLoading(true)
    Promise.all([
      fetch('/api/session').then(response => response.ok ? response.json() : null).catch(() => null),
      fetch('/api/boards').then(response => response.ok ? response.json() : null).catch(() => null),
    ]).then(([session, boardList]) => {
      if (!active) return
      setManifest(session?.manifest)
      setBoards(boardList?.boards ?? [])
      setLoading(false)
    })
    return () => { active = false }
  }, [open])

  function run(value: string) {
    if (value === 'view:boards') { onOpenBoard(); return }
    if (value === 'view:library') { onOpenLibrary(); return }
    if (value === 'view:protocol') { onOpenLibrary('protocol'); return }
    if (value.startsWith('board:')) { onOpenBoard(value.slice(6)); return }
    if (value.startsWith('process:')) { onOpenLibrary(value.slice(8)); return }
    if (value.startsWith('diagram:')) { onOpenLibrary(value.slice(8)) }
  }

  const processes = Object.entries(manifest?.processes ?? {})
  const diagrams = Object.entries(manifest?.diagrams ?? {})

  return <Dialog open={open} onOpenChange={setOpen}>
    <DialogTrigger shortcut="mod+k" render={<button type="button" className="rail-button" aria-label="Search workspace" />}>
      <span className="rail-icon" aria-hidden="true"><Icon name="search" size={18} /></span><small>Search</small>
    </DialogTrigger>
    <DialogContent className="dialog command-dialog">
      <DialogTitle>Search workspace</DialogTitle>
      <Command onAction={value => { setOpen(false); run(value) }}>
        <div className="command-search-row" data-slot="row">
          <Icon name="search" size={17} />
          <CommandInput aria-label="Search workspace" placeholder="Search processes, diagrams, boards…" />
        </div>
        <CommandEmpty>{loading ? 'Loading workspace…' : 'No matches found.'}</CommandEmpty>
        <CommandList>
          <CommandGroup>
            <CommandGroupLabel>Views</CommandGroupLabel>
            <CommandItem value="view:boards" keywords={['boards', 'masterboard', 'workspace']}>
              <CommandItemIcon><Icon name="boards" size={15} /></CommandItemIcon>
              <span>Go to boards</span>
            </CommandItem>
            <CommandItem value="view:library" keywords={['library', 'overview', 'documents']}>
              <CommandItemIcon><Icon name="library" size={15} /></CommandItemIcon>
              <span>Go to library</span>
            </CommandItem>
            <CommandItem value="view:protocol" keywords={['protocol', 'method']}>
              <CommandItemIcon><Icon name="protocol" size={15} /></CommandItemIcon>
              <span>Read research protocol</span>
            </CommandItem>
          </CommandGroup>
          {boards.length > 0 && <CommandGroup>
            <CommandGroupLabel>Boards</CommandGroupLabel>
            {boards.map(board => <CommandItem key={board.id} value={`board:${board.id}`}
              keywords={[board.title, 'board', board.kind === 'master' ? 'masterboard' : 'study']}>
              <CommandItemIcon><Icon name={board.kind === 'master' ? 'boards' : 'folder'} size={15} /></CommandItemIcon>
              <span>{board.title}</span>
              <CommandShortcut>Revision {board.revision}</CommandShortcut>
            </CommandItem>)}
          </CommandGroup>}
          {processes.length > 0 && <CommandGroup>
            <CommandGroupLabel>Processes</CommandGroupLabel>
            {processes.map(([id, process]) => <CommandItem key={id} value={`process:${id}`}
              keywords={[title(id), id, String(process.path ?? '')]}>
              <CommandItemIcon><Icon name="process" size={13} /></CommandItemIcon>
              <span>{title(id)}</span>
              <CommandShortcut>{String(process.path ?? '')}</CommandShortcut>
            </CommandItem>)}
          </CommandGroup>}
          {diagrams.length > 0 && <CommandGroup>
            <CommandGroupLabel>Diagrams</CommandGroupLabel>
            {diagrams.map(([id, diagram]) => <CommandItem key={id} value={`diagram:${id}`}
              keywords={[title(id), id, String(diagram.path ?? ''), String(diagram.kind ?? '')]}>
              <CommandItemIcon><Icon name="diagram" size={14} /></CommandItemIcon>
              <span>{title(id)}</span>
              <CommandShortcut>{String(diagram.kind ?? 'diagram')}</CommandShortcut>
            </CommandItem>)}
          </CommandGroup>}
        </CommandList>
      </Command>
      <div className="command-foot" aria-hidden="true">
        <span><kbd>↑</kbd><kbd>↓</kbd> navigate</span>
        <span><kbd>Enter</kbd> open</span>
        <span><kbd>Esc</kbd> close</span>
      </div>
    </DialogContent>
  </Dialog>
}
