# Handover: Spec Workbench

Written 2026-11-22. Covers what exists, what was decided, and what is still open.

## What this product is

A local research-review tool. A Python server (`src/spec_workbench/`) reads a
repository's design manifest (`design.yaml`), diffs committed design records
against the working tree, and serves a React app (`web/src/`) where a person can
sketch a study, pin a design for review, and sign it off.

Three surfaces, deliberately different in role:

| Surface | Owns | Can write |
|---|---|---|
| Board | Freeform cards, connections, threads, review snapshots | Yes (SQLite) |
| Library (reading room, no document open) | A projection of the repository manifest | No |
| Pipeline (above the process grid) | The processes' `depends_on` graph, read-only | Export only |
| Document view | One registered record, with tabs | Source editor, checkpoint, disposition |

The governing rule is in `docs/design/library-pipeline-board.md`: a repository
item is read-only where it is presented, and anything a person invents lives on
a board. Custom processes are created on the board, never in the Library, so
the two can never disagree about what a process is.

## State

- Web: 88 tests, `tsc` clean, Vite build green.
- Python: 103 tests, `ruff check` and `ruff format --check` clean.
- TUI: 1 test, typecheck clean.
- Formal verification: two TLA+ models (`skills/verify-board-reviews/` and
  `skills/verify-boards/`) verified with TLC and mirrored by Python state-machine
  test suites (`tests/test_board_reviews_state_machine.py` and
  `tests/test_board_state_machine.py`).
- Pre-push gate runs all of the above via `hk` (see `AGENTS.md`).

Layout:

```
src/spec_workbench/     cli.py (Git/DVC CLI + Mermaid display opener)
                        server.py (route table) design.py boards.py
                        board_workspace.py board_reviews.py
                        board_review_validation.py board_review_markdown.py
                        board_review_store.py review.py evidence.py
web/src/                App.tsx BoardWorkspace.tsx DesignReviews.tsx
                        library.tsx Pipeline.tsx pipeline.ts DiffView.tsx
                        workspace.ts trace.ts labels.ts drafts.ts
tests/                  test_*.py, including CLI, security, and state-machine suites
examples/               grouped-cohort-study/, rag-retrieval-eval/, workflows/
docs/design/            design records, the spec above
```

## Decisions already made (do not reopen)

- **Palette.** One neutral family, green-black chrome, cream paper, sage accent
  for selection only. Rules and ban list in `web/DESIGN.md`. Tokens
  `--paper-review`, `--paper-caption`, `--paper-rule`, `--ease-out`,
  `--motion-fast` live in `web/src/style.css`.
- **`/deslop`.** The `cursor-team-kit` plugin is not installed and no configured
  marketplace provides it. The operator accepted `code-simplification` plus a
  no-comments pass as the substitute. Recorded in `AGENTS.md`.
- **Per-line blame gutter.** Deliberately not built. The grouped attribution
  table is the decision.
- **Board cards show review state.** 4 of 5 cards on the study board carry an
  "In review" badge; the unpinned card does not.
- **Motion.** No animation library. One curve, one duration, both tokenised.
- **One worktree per concurrent agent.** Recorded in `AGENTS.md` after two
  agents interleaved commits in one checkout.

## Closed backend and UI audit items

Backend (`src/spec_workbench/`):

1. `server.py` dispatches `do_GET` and `do_POST` through declarative route tables
   (`GET_ROUTES` and `POST_ROUTES`) with token and origin checks enforced before
   route execution.
2. Required query and JSON fields validate through `_require_param` and
   `_require_field`, returning `400` with the missing key name instead of `500`.
3. `board_reviews.py` is split into four focused modules
   (`board_review_validation.py`, `board_review_markdown.py`,
   `board_review_store.py`, and the `board_reviews.py` state machine).
4. `Tree.read` and `verify_path` are covered by explicit traversal, absolute-path,
   and out-of-tree symlink refusal tests.
5. `server.py` logs one structured `METHOD /path -> status (X.Xms)` line per API
   request to stderr.
6. Token and origin rejection paths on `POST` endpoints are covered in
   `tests/test_server.py`.

Frontend (`web/src/`):

1. Pipeline DAG edges connect `centerBottom(dependency)` in the upper row to
   `centerTop(dependent)` in the lower row so connectors enter child nodes from
   above without looping below the bottom band.
2. `.board-inspector` and `.design-reviews` enforce `minmax(0, 1fr)` grid tracks
   and wrapping button labels so long checklist prompts never clip horizontally.
3. Trace waterfall edge ticks align flush (`0%` left-aligned, `100%`
   right-aligned) and `.trace-detail` styles the selected span card on paper.
4. Hover lifts are gated behind `@media (hover: hover) and (pointer: fine)` and
   pressable buttons have `scale(0.98)` active feedback.

## How to verify anything

```sh
just test        # python, web, tui
just build       # web build + tui typecheck
uv run spec serve --port 8790     # then browse to it
```

Serving a worktree's build needs `SPEC_WEB_ASSETS=$PWD/web/dist`, because the
server reads `web/dist` from disk per request and the default is the main
checkout.

Scratch board for UI work: `0cd6e4df20784042b8e6418adeb54112` (safe to mutate,
it is a copy). Real board with an open review: `c741452ca28f4468ad61d909025c1dc9`.

## Working notes that cost time to learn

- The server sends a CSP of `default-src 'self'`, so injecting probe scripts
  into the page is blocked. Measure with `browser_evaluate` instead.
- `web/dist` is served from disk, so a rebuild is enough for a live check, but a
  *worktree* build is invisible to the main server.
- jsdom has no layout and no `matchMedia`. Anything that depends on measured
  geometry must be proven in a real browser, not in vitest.
- jsdom needs `ResizeObserver` stubbed for the toast region.
- Existing text is not translated; all copy is British-ish English with
  sentence case.
