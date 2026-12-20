import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Input } from '@ui-sdk/react/input'
import { Icon } from './icons'
import type { Card } from './workspace'

export function BoardFind({ items, onSelect, onClose }: {
  items: Card[]
  onSelect: (item: Card) => void
  onClose: () => void
}) {
  const [query, setQuery] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const results = useRef<HTMLDivElement>(null)
  useEffect(() => { input.current?.focus() }, [])
  const needle = query.trim().toLowerCase()
  const matches = items.filter(item => !needle ||
    item.title.toLowerCase().includes(needle) || item.text.toLowerCase().includes(needle)).slice(0, 6)
  const choose = (item: Card) => { onSelect(item); onClose() }
  const keyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      onClose()
    } else if (event.key === 'Enter' && matches[0]) {
      event.preventDefault()
      choose(matches[0])
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      results.current?.querySelector<HTMLButtonElement>('button')?.focus()
    }
  }
  return <div className="board-find" role="search" aria-label="Find on board">
    <div className="board-find-row">
      <Icon name="search" size={15} />
      <Input ref={input} aria-label="Find item on board" placeholder="Find a card on this board"
        value={query} onValueChange={setQuery} onKeyDown={keyDown} />
      <kbd className="board-find-key">Esc</kbd>
    </div>
    {matches.length > 0
      ? <div className="board-find-results" ref={results}>{matches.map(item =>
        <button key={item.id} type="button" className="board-find-result" aria-label={`Go to ${item.title}`}
          onClick={() => choose(item)}>
          <strong>{item.title}</strong>
          <small>{item.kind === 'card' ? 'Process' : item.kind}</small>
        </button>)}</div>
      : <p className="board-find-empty" role="status">No cards match “{query.trim()}”.</p>}
  </div>
}
