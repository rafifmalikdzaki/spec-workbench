# Design system

Two surfaces, one product. The board is a workspace you manipulate; the
reading room is a document you read. Keep that distinction in structure,
never in colour family: both use warm paper, near-black ink, and terracotta.

## Visual direction

The reading room borrows the calm of Anthropic's editorial surfaces: warm oat
paper, near-black ink, a terracotta/clay accent, a serif voice for headings
and prose, and generous whitespace. The shell borrows Baseten's dashboard
structure: a bold sans display title, bento KPI cards, black pill actions,
and a pastel geometric mosaic.

The mosaic is one deterministic SVG component (`web/src/Mosaic.tsx`) with six
tile colours. It repeats as the four-tile rail mark, the Library hero art, and
the empty-board state. It is decorative (`aria-hidden`) and never carries
meaning; state always comes from text, icons, or the accent token.

## Palette

One warm neutral family. Chrome and canvas differ in lightness, not hue.
Terracotta marks selection, focus, and attention only. It is never a fill on
more than one control at a time and never a glow. Pastel mosaic tiles are the
only place colour appears without carrying state.

| Role | Token / selector | Value |
|---|---|---|
| Board chrome | `.board-app --workbench-chrome` | `#10100f` |
| Board canvas | `.board-app --workbench-bg` | `#151412` |
| Board panel | `.board-app --workbench-panel` | `#1b1917` |
| Board island | `.board-app --workbench-island` | `#1a1816` |
| Board edge (structural) | `.board-app --workbench-edge` | `#34312c` |
| Board hairline | `.board-app --workbench-hairline` | `#292622` |
| Board text | `.board-app --workbench-text` | `#f0eee6` |
| Board muted | `.board-app --workbench-muted` | `#a8a296` |
| Board accent | `.board-app --workbench-accent` | `#d98b6f` |
| Board accent strong (primary fill) | `.board-app --workbench-accent-strong` | `#f0eee6` |
| Board paper | `.board-app --workbench-paper` | `#faf9f5` |
| Board paper edge | `.board-app --workbench-paper-edge` | `#d5d0c3` |
| Board paper ink | `.board-app --workbench-paper-ink` | `#191919` |
| Board control edge | `.board-app --workbench-control` | `#7c7467` |
| Reading canvas | `:root --paper-page` | `#f0eee6` |
| Reading surface | `:root --paper-surface` | `#faf9f5` |
| Reading ink | `:root --paper-ink` | `#191919` |
| Reading rule (control edge) | `:root --paper-rule` | `#827c70` |
| Reading caption | `:root --paper-caption` | `#66645c` |
| Clay strong (accent text, focus) | `:root --clay-strong` / `--accent` | `#9c4c34` |
| Clay highlight (dark-surface fill) | `:root --clay` | `#cc785c` |
| Mosaic tiles | `Mosaic.tsx` / `--mosaic-*` | `#f5f1e7`, `#dce7d6`, `#e7dff0`, `#d9e5f2`, `#f6e1d6`, `#f0e5c8` |
| Shared rail | `.app-rail` background | `#111110` |

Cards are paper. The board is a dark warm desk with paper laid on it, and the
reading room is that same paper full page. That is the bridge: one paper tone,
one chrome tone, one accent family.

## Typography

- `--font-serif` is `"Iowan Old Style", "Palatino Linotype", Palatino, Georgia,
  serif`. Use it for document prose (`h1`–`h3`), Library section headings, and
  the Pipeline heading. Document headings stay below the page `h1`.
- System sans (`system-ui, sans-serif`) is for controls, the board, the Library
  hero display, KPI numerals, and card titles. The hero display uses heavy
  weight and tight tracking for the Baseten dashboard energy.
- `--font-mono` (`ui-monospace, SFMono-Regular, Consolas, "Liberation Mono",
  monospace`) is for kickers, eyebrows, field labels, counts, paths, and
  shortcut legends; uppercase labels carry `.1em`–`.13em` tracking.

## Rules

- `@layer ui-sdk` stays at the top of `style.css`. Never inline shared state colours.
- The shared shell is a 68px dark rail on the left for surface switches (`aria-current="page"`), then a 218px contextual sidebar. The reading sidebar is paper and lists overview, protocol, processes, and diagrams from the manifest/report; the board sidebar is dark chrome and lists workspaces from `Workspace.boards`. Neither owns data. Hide contextual sidebars at 1100px and the rail at 900px, where each surface's existing navigator takes over.
- Icons come from the local `web/src/icons.tsx` set (24px grid, 1.8 stroke, `currentColor`, always `aria-hidden`). Do not add an icon dependency or mix Unicode glyphs into primary navigation.
- The Library opens with a hero card (kicker, bold sans title, one-line orientation copy, mosaic art) and four clickable bento KPI cards. KPI cards are projections of the report, not new state: Processes and Diagrams reset filters and scroll to their section; Affected and Need review toggle the matching status filter and expose `aria-pressed`. Attention cards use the clay tint.
- Reading surfaces use the semantic tokens in `style.css` (`--paper-page`, `--paper-surface`, `--paper-edge`, `--paper-line`, `--paper-wash`, `--paper-ink`, `--paper-input`, `--accent`, `--accent-soft`, `--accent-contrast`). Form and control edges use `--paper-rule` (3.57:1 on the page, 3.93:1 on a surface); the board uses `--workbench-control` `#7c7467` for interactive chrome edges (3.92:1 on canvas, 4.09:1 on chrome).
- The command palette (`mod+k`) is a paper dialog outside the board surface, with explicit light tokens, a 42rem width, and a footer shortcut legend. It searches views, boards, processes, and diagrams. `App` syncs document ids with the shell through `onSurfaceSync`; board selection writes `?board=`, document tabs use `?tab=`, and the leave guard blocks route changes while a source draft is unsaved. `mod+s` saves an active source draft.
- `style.css` pins `color-scheme: light` on `.layout` and maps `--ui-*` there.
  `web.css` sets `color-scheme: light dark` on `:root`, so without the pin OS dark
  mode resolves `light-dark()` to dark tokens on cream. Keep the pin.
- `board.css` sets `color-scheme: dark` on `.board-app`. Do not add a light theme
  to the board; contrast changes happen through tokens, not through a second scheme.
- The board canvas is full-bleed inside the shell. `board-space` is a `<main>`, so reset the global `main` padding and `max-width` or the canvas gets an unintended margin. Keep the floating-island system: mode switch and cream Add pill bottom-centre, view toggles (find, grid snap, minimap) top-right, zoom/Fit/Tidy pill bottom-right, minimap and revision status bottom-left, and the contextual selection bar above the tools. Below 760px of stage width (`data-compact`), move the toolbar and find island left and hide the revision chip so they never collide with zoom or view options; below 840px hide the minimap. Narrow list mode hides every canvas island.
- Board cards are 12px paper islands with a 40px handle, kind-coloured icon tile, pill badges, pill link buttons, a 20px circular resize grip that appears only for the single selected card, and four clay connection ports that show on hover, selection, or Connect mode. The whole card drags except nested buttons; selected cards use the 2px clay outline. Frames are solid dark dashed containers behind cards, not translucent overlays.
- Canvas chrome uses one 46px toolbar row and 34px rounded controls; focus rings stay clay. Do not add a second accent fill while a mode or selection is active.
- Board find (`Ctrl/Cmd+F` or the view-options search button) opens a floating top-centre island that filters card titles and text, focuses the first match on Enter, and recentres with a minimum 0.8 zoom while selecting the card. In compact stages the island anchors left so it never collides with view options.
- Canvas interactions live in `web/src/boardEngine.ts` as pure functions: world/screen conversion, zoom-around-pointer, fit insets, 8px grid snapping, uniform-grid spatial indexing for marquee selection and off-screen culling once a board passes 120 cards, direction-aware cubic link routing using facing card edges, and minimap projection. `BoardMinimap`, `BoardConnections`, `BoardWorkspace`, and the browser suite consume those functions; keep behaviour out of CSS where it needs tests.
- Board pointer model: whole-card drag (selected group moves together with the pointer card as snap lead), marquee on empty canvas in Select mode, Space/middle-button pan from anywhere, pan-tool background pan, wheel/two-finger scroll pan, `Ctrl/Cmd`+wheel or pinch zoom to the pointer, Shift-click / Shift+Enter selection toggle, `Ctrl/Cmd+D` duplicate (unique `copy` titles), `Ctrl/Cmd+F` find, `A` Add, `V`/`H`/`C` tools, `M` minimap, `G` grid snap, arrow keys move cards 16px or 48px with Shift and move the whole selection when the focused card is part of it; focused canvas arrows pan the view. The empty board advertises the first three gestures. Each board remembers its camera in `sessionStorage` (`board-camera:<id>`) and restores it on return or reload without re-running the first fit.
- `diff.css` restates every `--diff-*` colour from the paper palette: sage tints for additions, clay tints for deletions, clay focus ring. Do not add a second hue family there.
- Components come from `@ui-sdk/react` entries. Do not add a second component
  library or copy styled components into the app.
- Radius: 10–12px on bento cards, panels, and the hero; 6–8px on controls, inputs, and icon tiles; 999px on top-level pill actions (Library board link, protocol arrow, status chips). Shadows stay soft and warm-tinted; no glow, no hard offset.
- Focus: 2px solid accent, 2px offset. Keyboard-only (`:focus-visible`). On the dark board the ring is `#d98b6f`.
- Motion: 160ms `cubic-bezier(.23, 1, .32, 1)` on transform, background-color, border-color, and opacity. No entrance animation for keyboard-initiated actions. Honour `prefers-reduced-motion`.
- Hover and press: gate hover lifts (`translateY(-1px)` or `-2px`) behind `@media (hover: hover) and (pointer: fine)` so touch devices never hold a sticky hover transform. Give pressable buttons subtle `:active:not([disabled])` feedback (`scale(0.98)` or `0.995`).
- Inspector containment: `.board-inspector` and `.design-reviews` use
  `grid-template-columns: minmax(0, 1fr)` with `min-width: 0` and wrapping
  action labels so long checklist prompts never expand the 370px drawer past its
  horizontal bounds.
- Pipeline DAG edges: acyclic downward edges connect `centerBottom(dependency)`
  in the upper band to `centerTop(dependent)` in the lower band.

## Contrast floor

- Body text 4.5:1, large text 3:1, control edges and the floating tool and zoom
  clusters 3:1 against the canvas.
- Any new colour pair ships only after a computed probe in both light and dark OS
  emulation. jsdom cannot see colour. Key measured pairs: `--paper-caption` on
  page 5.10:1, `--clay-strong` on surface 5.70:1, `--paper-rule` on page 3.57:1,
  board muted on canvas 7.25:1, board control on canvas 3.99:1, board control on
  chrome 4.13:1, board accent on canvas 6.90:1, island border on canvas 3.31:1.

## Banned by the critique

- Green-black chrome or sage-green accent tokens from the previous palette
  (`#14211d`, `#1a2620`, `#7fb59b`, `#cfe8da`).
- Neon mint fills (`#a1ebda`) on pressed controls.
- Blue-slate surfaces (`#121a27`, `#d5e0f1`) or blue-grey wires (`#93adc9`). The
  mosaic's pastel blue (`#d9e5f2`) is a tile fill only, never a surface or wire.
- Frosted or translucent cards over the canvas.
- Docked toolbars or global `main` padding shrinking the canvas away from the shell chrome.
- A minimap rendered from a separate store or a link route that does not choose a facing card edge.
- Blueprint dot grid above 1px at full opacity.
- `text-transform: capitalize` on rail items, which mangles identifiers
  (`leakage-scenario` becomes `Leakage Scenario`). Capitalise the first letter in
  code instead.
- A primary button whose label is capitalised by CSS rather than written that way.

## References

The board canvas and interaction model borrow patterns, not branding, from
current canvas tools:

- tldraw, floating-island UI zones and viewport culling:
  <https://tldraw.dev/sdk-features/ui-components>,
  <https://tldraw.dev/sdk-features/performance>,
  <https://tldraw.dev/sdk-features/culling>
- Miro, board bars and canvas navigation controls:
  <https://help.miro.com/hc/en-us/articles/360017730553-Toolbars>
- FigJam, select/move/selection and keyboard accessibility:
  <https://help.figma.com/hc/en-us/articles/1500004292221-Select-move-and-order-objects-in-FigJam>,
  <https://www.figma.com/blog/introducing-keyboard-accessibility-features>
- React Flow, visible-element rendering and smooth edge routing:
  <https://reactflow.dev/api-reference/react-flow>,
  <https://reactflow.dev/api-reference/utils/get-smooth-step-path>
- Screenrove, canvas editor toolbar and panel patterns:
  <https://screenrove.com/blog/canvas-editor-ui-design>
