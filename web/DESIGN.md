# Design system

Two surfaces, one product. The board is a workspace you manipulate; the
reading room is a document you read. Keep that distinction in structure,
never in colour family.

## Palette

One neutral family, green-black. Chrome and canvas differ in lightness, not
hue. Accent (sage green) marks selection, focus, and current state only. It is
never a fill on more than one control at a time and never a glow.

| Role | Token / selector | Value |
|---|---|---|
| Board chrome | `.board-app --workbench-chrome` | `#14211d` |
| Board canvas | `.board-app --workbench-bg` | `#1a2620` |
| Board edge | `.board-app --workbench-edge` | `#31443c` |
| Board text | `.board-app --workbench-text` | `#e9efe9` |
| Board muted | `.board-app --workbench-muted` | `#9aada3` |
| Accent | `.board-app --workbench-accent` | `#7fb59b` |
| Accent strong (primary fill) | `.board-app --workbench-accent-strong` | `#cfe8da` |
| Paper | `.board-app --workbench-paper` | `#f4f1e8` |
| Paper edge | `.board-app --workbench-paper-edge` | `#d9d3c4` |
| Paper ink | `.board-app --workbench-paper-ink` | `#1f2a24` |
| Reading canvas | `:root` background | `#f4f1e8` |
| Reading surface | `.layout --ui-background` | `#fbf8f0` |
| Reading rail | `.rail` background | `#14211d` |

Cards are paper. The board is a dark desk with paper laid on it, and the
reading room is that same paper full page. That is the bridge: one paper tone,
one chrome tone, one accent.

## Rules

- `@layer ui-sdk` stays at the top of `style.css`. Never inline shared state colours.
- The shared shell is a 68px dark rail on the left for surface switches (`aria-current="page"`), then a 218px contextual sidebar. The reading sidebar is paper and lists overview, protocol, processes, and diagrams from the manifest/report; the board sidebar is dark chrome and lists workspaces from `Workspace.boards`. Neither owns data. Hide contextual sidebars at 1100px and the rail at 900px, where each surface's existing navigator takes over.
- Icons come from the local `web/src/icons.tsx` set (24px grid, 1.8 stroke, `currentColor`, always `aria-hidden`). Do not add an icon dependency or mix Unicode glyphs into primary navigation.
- Overview KPIs are paper cards with a 30px number, a caption, and one icon tile; attention uses the existing ochre tint. Keep them as projections of the same report, not new state.
- `style.css` pins `color-scheme: light` on `.layout` and maps `--ui-*` there.
  `web.css` sets `color-scheme: light dark` on `:root`, so without the pin OS dark
  mode resolves `light-dark()` to dark tokens on cream. Keep the pin.
- `board.css` sets `color-scheme: dark` on `.board-app`. Do not add a light theme
  to the board; contrast changes happen through tokens, not through a second scheme.
- Components come from `@ui-sdk/react` entries. Do not add a second component
  library or copy styled components into the app.
- Type: system sans for all UI. Georgia only for document prose and the page h1
  in the reading room. Document headings stay below the page h1.
- Radius: 6px. Shadows: one soft pair (`0 1px 2px`, `0 6px 16px -10px`). No glow,
  no hard offset.
- Focus: 2px solid accent, 2px offset. Keyboard-only (`:focus-visible`).
- Motion: 160ms `cubic-bezier(.23, 1, .32, 1)` on transform and opacity. No
  entrance animation for keyboard-initiated actions. Honour `prefers-reduced-motion`.
- Hover and press: gate hover lifts (`translateY(-1px)`) behind
  `@media (hover: hover) and (pointer: fine)` so touch devices never hold a
  sticky hover transform. Give pressable buttons subtle `:active:not([disabled])`
  feedback (`scale(0.98)`).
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
  emulation. jsdom cannot see colour.

## Banned by the critique

- Neon mint fills (`#a1ebda`) on pressed controls.
- Blue-slate surfaces (`#121a27`, `#d5e0f1`) or blue-grey wires (`#93adc9`).
- Frosted or translucent cards over the canvas.
- Blueprint dot grid above 1px at full opacity.
- `text-transform: capitalize` on rail items, which mangles identifiers
  (`leakage-scenario` becomes `Leakage Scenario`). Capitalise the first letter in
  code instead.
- A primary button whose label is capitalised by CSS rather than written that way.
