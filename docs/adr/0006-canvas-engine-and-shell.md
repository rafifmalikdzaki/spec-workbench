# ADR 0006: Canvas engine and shell

- Status: Accepted
- Date: 2026-12-20
- Owners: spec-workbench maintainers

## Context

The board is a manipulated workspace, not a document. It already carries
camera, snapping, marquee selection, off-screen culling, edge routing, and
minimap projection as pure functions in `web/src/boardEngine.ts`, with board
content and review state behind validated operations in SQLite. The shell
adds a command palette (`mod+k`), a leave guard for unsaved drafts, and board
selection in the URL.

The redesign changes what the canvas must be. Scene content becomes durable
manifests and parts in the object store (ADR 0005), edits become local-first
operations that sync asynchronously, and merges can conflict. The canvas
therefore needs a typed scene model of its own, a rendering path that keeps
rich content editable, and an interaction contract where conflicts surface
as choices. It also needs to host custom review and artifact shapes that
carry workbench semantics, such as review status, evidence links, and
artifact state badges, rather than generic drawing semantics.

## Decision

**Build an in-house Canvas 2D scene engine.** The engine renders the scene
graph to Canvas 2D and owns camera, hit-testing, routing, undo integration,
and selection. Rich content lives in DOM overlays projected over the canvas:
text editing happens in a real text control, Mermaid diagrams render as DOM
content, and artifact cards render as DOM. The scene graph is the source of
truth. Overlays are views onto nodes, never a second store of scene state.

**Ship a semantic accessibility tree beside the canvas.** Every scene node
has a DOM counterpart with a name, role, and selection state, so the full
board is reachable and operable by keyboard and assistive technology without
a pointer. Canvas rendering alone never carries meaning that the tree does
not also carry.

**Use a typed scene graph.** The graph has layers (ordered stacking and
grouping), frames (titled containers that other nodes belong to), and nodes
typed by kind. Connectors are shape-bound: an endpoint binds to a node by ID
plus an anchor side, or to a free point in scene coordinates. Bindings by ID
mean a moved node carries its connectors with it, and routing recomputes
from the graph rather than from stale rendered positions.

**Keep a canvas-first shell.** The canvas is the primary surface. Command
search opens from the keyboard and reaches views, boards, processes, and
diagrams. Keyboard flow covers tool switching, node creation, movement,
connection, find, zoom, and layer and frame operations without pointer-only
paths. The minimap stays as the orientation projection of the same camera.
Templates provide starting boards with frames, processes, and connections
already bound.

**Autosave is local-first with stable operation IDs.** Edits apply locally
at once and persist as a recoverable draft before any network round trip.
Each operation carries a stable ID generated with the edit, so a retry after
a crash, a closed tab, or a dropped connection replays the same operation
instead of minting a new one. Receipts in the catalog make retries safe, per
ADR 0005.

**Conflicts get a choice UI.** When async sync or a merge produces a
conflict, the shell presents the competing field values and the common
ancestor, and the user picks the outcome per field or per item. There is no
silent rebase and no last-writer-wins. A choice becomes a new operation with
its own stable ID, so an undo of the choice is an ordinary edit.

## Options considered

1. **Embed Excalidraw.** Rejected. Excalidraw is a capable host editor, and
   that is the problem. Custom review and artifact shapes would be guests in
   a foreign element model and file format, rendered and persisted on its
   terms. Every workbench-specific behaviour, from review pinning to
   artifact badges to our manifest and parts split, would fight the host
   editor's lifecycle instead of composing with it.
2. **Adopt tldraw.** Rejected. Tldraw brings the same host-editor friction
   for custom shapes, and adds its own constraints: its licensing terms for
   production use, watermark expectations when unlicensed, and a bundle cost
   that lands on every load of a tool whose users mostly need boards, not a
   general drawing platform.
3. **In-house Canvas 2D engine with DOM overlays.** Chosen. It keeps the
   scene model, persistence, and custom shapes on our own terms and reuses
   the pure-function engine style the board already has.

The honest cost of the third option: we own the quality ceiling. Connector
routing, undo granularity, hit-testing tolerance, overlay projection during
camera movement, and text editing behaviour are ours to build and ours to
get wrong. There is no upstream fix queue for a bad routing curve or a
flaky undo stack. The mitigation is contract discipline. Routing, geometry,
and hit-testing stay pure functions over the scene graph, so they are
unit-testable without a browser, and the semantic tree gives a second path
when a rendering detail fails.

## Migration constraints

- The scene graph serializes as the immutable manifest plus parts defined in
  ADR 0005. Existing boards convert through the same offline migration, and
  connector endpoints validate after conversion: every bound endpoint names
  a live node and anchor side, or a free point.
- Operation semantics carry over. Revision checks, field versions, retired
  IDs, and receipt matching keep their current meanings at the operation
  boundary, per ADR 0001 and ADR 0005.
- Camera and per-board view state stay session-scoped and out of the scene
  graph. A camera is a view, not content, and converting a board must not
  bake one user's camera into another user's scene.

## Constraints

- `web/DESIGN.md` still governs. Canvas chrome uses the existing design
  tokens, shared state colours are never inlined, and terracotta marks
  selection, focus, and attention only. The existing contrast floor for
  tokens and control edges still applies to every new canvas and shell
  control. A new element that needs a colour outside the token set is a
  design-system change, not a canvas shortcut.
- Real-Chromium verification is required for layout, colour, overlay
  projection, and visibility claims. jsdom cannot prove any of those, so
  engine and shell changes land with a browser walkthrough at the built
  assets, not only unit tests.
- The narrow list mode is retained. On narrow viewports the same cards
  render as a list with an Add sheet, and that mode must reach the same
  operations as the canvas, not a read-only subset.

## Open questions

- Which routing style is the default for shape-bound connectors, orthogonal
  or curved, and what happens to a stored route when it crosses a frame?
- What hit-testing tolerance and touch targets does the engine guarantee,
  and how does that interact with dense boards at low zoom?
- How are DOM overlays batched during fast pan and zoom so text editing and
  Mermaid rendering do not lag the camera?
- Do free-point connectors re-anchor when a nearby node moves, or do they
  stay fixed until the user rebinds them?
- How are templates versioned when the scene graph gains node kinds?
