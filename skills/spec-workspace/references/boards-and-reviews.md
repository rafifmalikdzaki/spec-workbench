# Collaborative Boards and Pinned Design Reviews

## 1. Board Item Kinds & Topological Auto-Layout

Boards support five item kinds (`card`, `note`, `mermaid`, `frame`, `link`) and
directed labeled connections (`links`).

- **Materialize `design.yaml` stages onto a board (`populate-dag`):**
  ```sh
  uv run spec board populate-dag BOARD_ID
  ```
  Creates one `card` item per process with `ref: "artifact:<process_id>"` and
  connects them according to `depends_on` (`upstream -> downstream`), arranged in
  topological rows. Running `populate-dag` again is idempotent for existing
  `artifact:<process_id>` cards and links.
- **Deterministic topological auto-layout (`layout` / web `Tidy`):**
  ```sh
  uv run spec board layout BOARD_ID
  ```
  Computes longest-path dependency ranks across connected non-frame items, places
  each rank in a horizontal row, and packs unconnected standalone items into a
  3-column grid below the connected graph.

## 2. Per-Field Optimistic Concurrency (CAS)

Each board item tracks independent version counters for `title`, `text`, `kind`,
`x`, `y`, `width`, `height`, and `ref`.
- Two editors modifying different fields of the same card (e.g., one drags `(x, y)`
  while another edits `text`) never conflict.
- `spec board edit BOARD_ID ITEM_ID --text "..."` automatically fetches the
  current version of the edited fields before submitting `item_edit`.
- Removing an item (`spec board rm`) or renaming a board (`spec board rename`)
  checks `expected_revision` against the board's current `revision`.

## 3. Pinned Design Review Lifecycle

A design review pins an immutable content-addressed snapshot (`digest`) of the
selected board items, internal links, unresolved threads, linked artifact hashes,
and checklist items.

1. **Open a review:**
   - The review `owner` and `reviewers` must be valid identities, and `reviewers`
     cannot include the review author or the decision `owner`.
2. **Record checklist judgments and blockers:**
   - Only assigned `reviewers` can `judge` checklist items (`--pass` or `--fail`),
     open a `block` on a checklist item, or `resolve` a blocker.
   - Only the review `owner` (or an `admin`) can `respond` to an open blocker.
   - **Self-resolution rule:** When a review has 2+ assigned reviewers, a blocker
     opened by reviewer A must be resolved by a *different* assigned reviewer B
     after the owner responds.
3. **Approve and export:**
   - Approval (`spec review approve REVIEW_ID`) succeeds only when every assigned
     reviewer has judged every checklist item as `pass` and all blockers are
     resolved.
   - Export PR-ready Markdown or JSON with:
     ```sh
     uv run spec review export REVIEW_ID --format markdown
     ```
