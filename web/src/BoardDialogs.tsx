import { useState } from 'react'
import { Button } from '@ui-sdk/react/button'
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from '@ui-sdk/react/dialog'
import { Field, FieldLabel } from '@ui-sdk/react/field'
import { Input } from '@ui-sdk/react/input'
import { Textarea } from '@ui-sdk/react/textarea'
import type { Board } from './workspace'

export function NewBoard({ close, save, pending }: {
  close: () => void
  save: (title: string, data?: unknown) => Promise<Board | undefined>
  pending: boolean
}) {
  const [title, setTitle] = useState('')
  const [importing, setImporting] = useState(false)
  const [json, setJson] = useState('')
  const [error, setError] = useState('')
  return <section className="board-create" aria-label="Create or import a board">
    {importing
      ? <Field><FieldLabel>Board export JSON</FieldLabel><Textarea value={json} onValueChange={setJson} rows={5} /></Field>
      : <Field><FieldLabel>Board title</FieldLabel><Input value={title} onValueChange={setTitle} maxLength={100} /></Field>}
    <div className="board-actions">
      <Button data-primary disabled={pending || !(importing ? json.trim() : title.trim())}
        onClick={async () => {
          setError('')
          let data
          try { if (importing) data = JSON.parse(json) } catch { setError('Enter a valid board export.'); return }
          if (await save(title.trim(), data)) close()
        }}>{importing ? 'Import board' : 'Create board'}</Button>
      <Button onClick={() => setImporting(!importing)}>{importing ? 'Create a blank board' : 'Use a board export'}</Button>
      <Button onClick={close}>Cancel</Button>
    </div>
    {error && <p role="alert" className="board-error">{error}</p>}
  </section>
}

export function HelpDialog() {
  return <Dialog>
    <DialogTrigger render={<Button />}>Help</DialogTrigger>
    <DialogContent className="dialog help-dialog">
      <DialogTitle>Working in Spec Workbench</DialogTitle>
      <h3>Sketch a study</h3>
      <p>Add a process, note, Mermaid diagram, frame, or link. Drag a card to move it and drag its bottom-right corner to resize. Use Connect to draw a dependency between two items. Select a card to edit it, discuss it, or remove it.</p>
      <h3>Pin a design for review</h3>
      <p>Open <strong>Design review</strong>, then <strong>New design review</strong>. Name reviewers other than yourself and the decision owner, check the items to pin, and record how the claim gets verified. Reviewers judge each check, block what needs work, and sign off on the pinned snapshot. Board edits after that need a new revision.</p>
      <h3>Keyboard</h3>
      <dl className="help-keys">
        <dt><kbd>+</kbd> <kbd>-</kbd></dt><dd>Zoom in and out</dd>
        <dt><kbd>0</kbd></dt><dd>Fit the board to the window</dd>
        <dt>Scroll / two-finger drag</dt><dd>Pan the canvas</dd>
        <dt><kbd>Ctrl/Cmd</kbd> + wheel</dt><dd>Zoom around the pointer; trackpad pinch works too</dd>
        <dt><kbd>Space</kbd> + drag</dt><dd>Temporary Hand tool</dd>
        <dt><kbd>V</kbd> <kbd>H</kbd> <kbd>C</kbd></dt><dd>Select, Hand, or Connect tool</dd>
        <dt>Drag empty canvas</dt><dd>Marquee-select cards in Select mode</dd>
        <dt>Shift + click or Shift + Enter</dt><dd>Add or remove a card from the selection</dd>
        <dt><kbd>Ctrl/Cmd</kbd> + <kbd>D</kbd></dt><dd>Duplicate selected cards</dd>
        <dt><kbd>Ctrl/Cmd</kbd> + <kbd>F</kbd></dt><dd>Find and centre a card on the board</dd>
        <dt>Arrow keys</dt><dd>Move cards 16px, or 48px with Shift; with canvas focus, pan the view</dd>
        <dt><kbd>A</kbd></dt><dd>Open Add to choose an item to add</dd>
        <dt><kbd>M</kbd> / <kbd>G</kbd></dt><dd>Toggle minimap / snap to grid</dd>
        <dt><kbd>Ctrl/Cmd</kbd> + <kbd>K</kbd></dt><dd>Search boards, processes, diagrams, and views</dd>
        <dt><kbd>Ctrl/Cmd</kbd> + <kbd>S</kbd></dt><dd>Save an active source draft in the reading room</dd>
        <dt>While Add is open</dt><dd><kbd>C</kbd> adds a process, <kbd>N</kbd> a note, <kbd>M</kbd> a Mermaid diagram, <kbd>F</kbd> a frame, <kbd>L</kbd> a link; Enter adds the highlighted one and <kbd>Esc</kbd> closes Add</dd>
        <dt><kbd>Esc</kbd></dt><dd>Return to Select and close the details panel</dd>
      </dl>
      <p className="help-more"><a href="https://github.com/rafifmalikdzaki/spec-workbench/blob/main/docs/boards.md" target="_blank" rel="noreferrer">Boards and design reviews reference</a></p>
      <DialogClose render={<Button />}>Close</DialogClose>
    </DialogContent>
  </Dialog>
}
