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

`main` at `0c98716`, level with `origin/main`.

- Web: 88 tests, `tsc` clean, Vite build green.
- Python: 52 tests, `ruff check` and `ruff format --check` clean.
- TUI: 1 test, typecheck clean.
- Pre-push gate runs all of the above via `hk` (see `AGENTS.md`).

Layout:

```
src/spec_workbench/     server.py (router) design.py boards.py
                        board_workspace.py board_reviews.py review.py evidence.py
web/src/                App.tsx BoardWorkspace.tsx DesignReviews.tsx
                        library.tsx Pipeline.tsx pipeline.ts DiffView.tsx
                        workspace.ts trace.ts labels.ts drafts.ts
tests/                  test_*.py, plus two browser walkthroughs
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

## Known open items

Backend (`src/spec_workbench/`):

1. `server.py` is a hand-rolled `BaseHTTPRequestHandler` with a 12-branch
   `elif` chain in `do_GET` and a similar one in `do_POST`. Adding a route means
   editing both and remembering the token/origin check. No route table exists.
2. `params["id"]`, `params["from"]`, `body["mermaid"]` index request input
   directly. A missing key 500s through the generic handler rather than
   answering 400 with a message.
3. `board_reviews.py` is 714 lines holding validation, the state machine,
   persistence, export and markdown rendering.
4. Export (`/api/pipeline/export`) writes a fixed module path and is not
   registration-gated the way `/api/source` is. Verified safe today because the
   path is a constant, but nothing enforces that if someone parameterises it.
5. `Tree.read`/`verify_path` behaviour on symlinks and `..` was never audited.
6. No request logging. A 409 or a 500 leaves no trace to diagnose from.
7. `pytest` has no test for the `do_POST` token/origin rejection path.

Frontend leftovers: none blocking. The diff viewer added 22 kB gzip; if that
matters, react-diff-view can be swapped for a small custom renderer, but the
feature works.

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
