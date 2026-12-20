# Library, pipeline, and board: how the three surfaces divide

Status: proposed for review. Owner: operator. Decision owner: operator.

## Why this document exists

The reading room has been asked to be four things at once: a shelf of
documents, a flow diagram in the style of n8n, an editable canvas in the style
of Lucid Chart, and a place to add custom processes. Those are not four
features of one surface. Two of them contradict each other, and the
contradiction is what makes the design feel jumbled.

The contradiction: a **process** is a file in the repository with one canonical
position in a research method, owned by a named person and carrying decisions
and checks. A **board card** is a free object a person places, moves, wires and
deletes. A process cannot be both, because the file has exactly one truth and a
dragged box has none.

This document settles the division, then states what each surface does.

## The three surfaces

| Surface | What it is | Who owns the data | Editable |
|---|---|---|---|
| **Library** (reading room, no document open) | A shelf: protocol, processes, diagrams | Generated from the repository on every request | No |
| **Pipeline** (above the process grid) | A read-only flow of the processes and their `depends_on` edges | Same manifest, derived | No |
| **Board** | A freeform canvas of cards and connections | SQLite, board operations | Yes |

The rule that removes the contradiction: **a repository item is read-only wherever
it is presented — in the Library, in the Pipeline, and in the document view by
default — and everything a person invents lives on a board.** One deliberate
exception, already shipped, is the document view's Edit mode, which writes the
registered source file after an explicit Save. This document does not add a
second writing surface; the Library and the Pipeline never write. The board
never claims to be the canonical record of a repository file.

Every write in the product is one of four named things, and this document adds
only the fourth: the source editor's Save (`/api/source`), a checkpoint
(`/api/checkpoint`), a review disposition (`/api/disposition`), and a Pipeline
export. Nothing else writes, and the Library and the Pipeline never write
except through their export button.

## Library

### Landing

A reader who opens the reading room with no document selected sees the Library.
It contains, in order:

1. A shared left rail for Boards, Library, and Protocol, beside a paper
   navigation sidebar listing Overview, the research protocol, processes,
   diagrams, and review-needed dots.
2. A content bar with the `Spec Workbench / Research library` breadcrumb and a
   link back to boards.
3. An **Overview** hero with the bold `Library overview` title, orientation
   copy, and the decorative pastel mosaic.
4. An **Overview** row of four KPI cards for processes, diagrams, affected,
   and review-needed. Processes and Diagrams cards jump to their grid and clear
   filters; Affected and Review needed toggle the matching status filter.
5. A filter strip with one search field, two filters (status: All / Affected /
   Review needed; kind: diagrams only), and a result count matching the
   visible cards.
6. The protocol card, marked "Read this first", with an arrow affordance.
7. The **Pipeline** (see below).
8. The **Processes** grid, headed with its filtered count.
9. The **Diagrams** grid, headed with its filtered count.

Selecting any card opens that document in the existing document view, which
keeps its revision controls, checkpoint control and dispositions exactly where
they are today. The document view gains a control back to the Library. The open
document is kept in the URL as `?view=design&id=<id>` alongside the existing
`mode`, so a reload and a shared link both land on the same page.

### Process card

Fixed height of 176 pixels at every width, so the grid never rags. Fields in
visual priority order:

1. Name. One line, ellipsised, full text on hover.
2. Owner. One line.
3. Dependency chips: up to two process names plus `+N`. "No dependencies"
   when empty.
4. A counts line: decisions, diagrams, code paths, checks. Clamped to one
   line with a middle dot separator, so it never wraps and never resizes the
   card.
5. The path, in monospace, end-ellipsised.

States: the card most recently opened carries the accent edge. A card is
**affected** when the current comparison reports paths for that process, where
the comparison base is the same `base` the Impact tab uses (default `HEAD`,
overridable by the existing "Compare from" control). A card is **review needed**
when it is affected and has no recorded disposition for that base. The affected
marker and the review badge share one footer chip; the counts line never wraps
into them. Linked board and artifact cards keep a persistent open action and
show their repository path or linked board revision; the phone list surfaces
the same linked metadata, artifact state, and open action through the item
sheet.

### Data the Library reads

The Library reads one payload: `/api/session`, whose `manifest` field carries,
per process, `owner`, `depends_on`, `decisions`, `code`, `checks` and
`diagrams`, and per diagram `kind`, `nodes` and `path`. That is already what
the endpoint returns. The client type must be widened to declare those fields;
no new endpoint and no new query parameter is needed.

### Diagram card

A live Mermaid thumbnail, rendered lazily when the card comes within 200
pixels of the viewport and cached by source hash for the life of the page. A
card whose source fails to parse, or whose source cannot be fetched, shows a
neutral "Preview unavailable" placeholder and remains openable; the parse
error paragraph appears only in the document view. The card
shows the diagram name, its kind, and its node count.

### Pipeline

Above the process grid, a compact diagram of the processes and their
dependencies, laid out top to bottom by dependency depth: a process with no
dependencies sits at the top, a process that depends on another sits below it.
Each node is a rounded rectangle carrying the process name, coloured by review
state (neutral, affected, review needed). Edges are drawn from each process to
the processes it depends on.

Layout is fixed, so two people render the same picture:

- A process's row is `1 + max(row of each dependency)`, computed over the
  dependency graph with a memoised depth-first walk; a process with no
  dependencies is row 0.
- A cycle is possible in the manifest, so a dependency that is already on the
  walk's stack is skipped when computing depth and drawn as an edge with a
  `data-cycle` marker. It never blocks rendering and never throws.
- Within a row, nodes keep manifest order. Rows are separated by one gap of
  64 pixels; nodes in a row are separated by 24 pixels, and a row wider than
  the container wraps at the container edge.
- A node's width is its name's width plus 32 pixels, minimum 120, maximum
  240, ellipsised past the maximum.
- Colours: neutral paper, affected ochre `#a56c12`, review needed the same
  ochre with a badge. No other hue is introduced.

The Pipeline is read-only. Pressing a node opens that process.

The Pipeline is exported by a button that writes an equivalent Mermaid
`flowchart` to `docs/design/pipeline.mmd`. Export is a repository write, so it
is an explicit action with its own confirm, not a live sync.

Export needs a route that does not exist yet: the current source endpoint only
writes paths registered in the manifest, and the exported file is a new one.
The route is `POST /api/pipeline/export` with body `{mermaid: string,
expected: string | null}`. It writes the text atomically to the fixed path
`docs/design/pipeline.mmd` and replies `{hash}`. `expected` is the hash of that
file when the page read it, or `null` when the file did not exist; a mismatch is
a conflict, answered `409` with the current hash, and the file is not touched.
The export never reads design state to decide its content: the request carries
the exact text.

## Board

The board is unchanged in role: freeform cards, connections, threads, and
review snapshots. **Custom processes are created on the board, never in the
Library.** A person who wants a stage that is not in the repository adds a
board card of kind `card` and connects it. Promoting a board card into a
repository file is a separate, deliberate act that writes a file and opens a
pull request; it is out of scope here.

### Canvas engine and interaction

The board canvas is full-bleed inside the shared shell. The interaction engine
lives in `web/src/boardEngine.ts`: screen/world camera transforms,
zoom-around-pointer, fit insets, 8px grid snapping, a uniform-grid spatial
index for marquee selection and off-screen culling on boards above 120 items,
direction-aware cubic link routing that chooses facing card edges, and minimap
projection. The board also caches its camera per board in `sessionStorage` and
restores it on return or reload while skipping the one-time fit. Rendering stays
DOM cards plus one SVG wire layer so every card remains accessible and editable.

The pointer model is modern canvas-first: whole-card drag (nested buttons still
click), group drag from a multi-selection, marquee selection on empty canvas in
Select mode, Space or middle-button pan from anywhere, wheel/two-finger scroll
pan, `Ctrl/Cmd` + wheel or pinch zoom around the pointer, Shift-click or
Shift-Enter to extend selection, and `Ctrl/Cmd+D` to duplicate selected cards
with unique `copy` titles. The mode/add bar floats bottom-centre, view toggles
(find, grid snap, minimap) sit top-right, zoom/Fit/Tidy sit bottom-right, the
minimap and revision chip sit bottom-left, and a selection action bar appears
above the tools with Zoom to selection, Duplicate, and Clear selection. Below
760px of stage width the toolbar moves left and the revision chip hides; below
840px the minimap hides. Narrow viewports keep the card list and Add sheet.

Keyboard controls: `V` Select, `H` Pan, `C` Connect, `A` Add menu, `M` minimap,
`G` grid snap, `Ctrl/Cmd+F` find and centre a card, `+`/`-` zoom, `0` fit,
arrows move a focused card by 16px or 48px with Shift (and move the whole
selection when the focused card is selected), and arrows on a focused canvas pan
the view. The empty state names the first three pointer gestures. Each board
remembers its camera in `sessionStorage` and restores it on reload or board
switch without re-running the automatic first fit. Connections render as smooth
wires with knockout label chips, clay highlighting when an endpoint is selected,
and a dashed preview while choosing a destination; the four facing ports appear
on hover, selection, or in Connect mode. The inspector stays a right-hand drawer
on desktop and a bottom sheet on narrow screens.

## What is deliberately not built

- No drag-and-drop, node graph editor, or freeform canvas in the reading room.
- No editing of repository files from the Library, the Pipeline, or the
  document view beyond the existing source editor.
- No second store for processes. The board's store stays the only writable one.
- No live export. Export is a button that writes one file.
- No diagram thumbnail served from the backend. Thumbnails are rendered in the
  browser from source the page already has.

## Acceptance

1. Opening the reading room with no `id` shows the Library, its bar shows the
   product name and a link back to boards, and the document rail no longer
   exists.
2. The Library renders one card per process and one per diagram from the
   manifest, plus the protocol card.
3. Process cards are exactly 176 pixels tall at 1440 and at 390, and the
   counts line occupies one line.
4. The Pipeline draws one node per process and one edge per `depends_on`
   entry, with a process placed on a lower row than every process it depends
   on, and cycles drawn and marked rather than blocking.
5. Pressing a Pipeline node opens that process.
6. A diagram card with invalid Mermaid shows "Preview unavailable" and still
   opens.
7. Search filters the Processes and Diagrams grids with no network request,
   and the result count equals the number of visible cards.
8. Export writes `docs/design/pipeline.mmd` containing one node per process
   and one edge per dependency; declining the confirm leaves the file
   unchanged, and a stale `expected` hash is refused with the file unchanged.
9. At 390 pixels the Library is one column, has no horizontal overflow, and
   every card is reachable by keyboard and opens with Enter.
10. The board canvas fills the content area below its bars without global main
    padding, and the floating tool, view, zoom, minimap, and status islands do
    not overlap at 1440, 1024, 768, or 390 pixels.
11. A marquee selects intersecting cards without background frames; dragging
    any selected card moves the whole selection with the dragged card as the
    8px snap lead; Duplicate / `Ctrl/Cmd+D` creates uniquely titled copies.
12. The minimap reflects cards, links, selection, and the viewport and clicking
    or dragging it recentres the camera; links route from facing edges and
    highlight when either endpoint is selected.

## Open questions

None that block implementation. The promotion path for a board card into a
repository file is named as out of scope rather than left ambiguous.
