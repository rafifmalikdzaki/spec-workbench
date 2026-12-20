# Architecture

## architecture-shared-review

Use one Python engine for Git history and impact. Researchers edit registered
sources with a preview in the local workbench. A content hash protects each
save, and applying an agent proposal rechecks the reviewed input digest.
Git stages and commits stay under the developer's control.

Show the resolved dependency inventory beside its declared source, and call
out material dependency changes in impact review. Keep the observed execution
environment in each experiment record.

The GitHub App reports the affected owners and accepts native reviews that
cite the current impact digest. The workbench and terminal read the same
deterministic report. Evidence and trace payloads have independent storage
lifecycles.

The CLI provides a Git- and DVC-style workflow over `design.yaml`,
`design.lock.json`, and `spec/v*` checkpoints: automatic baseline resolution,
`status`, `diff --stat`, `dag` (sharing the browser pipeline layout and
launching a Mermaid-capable editor when a graphical display is present),
content-addressed `repro` stage checks cached in `.spec-workbench/repro.json`,
`verify` gates, `stage` edits, and `evidence` comparisons.

Verify the browser's report against the CLI, including a dependency-only
change. Check that stale source writes and stale proposals are refused.

Read-only requests reuse identical repository reads and batch pinned Git blob
reads in one request scope; write routes stay outside that scope. The cache is
per-request via a context variable and resets after the request, while pinned
snapshots resolve watched files with one `ls-tree` and one `cat-file` pair.

The shared presentation shell reads the URL surface choice only. Contextual
sidebars project existing state: the reading sidebar reads the manifest and
impact report, and the board sidebar reads the workspace board list. Narrow
viewports hide those sidebars and keep the surface navigators and item lists.

The global command palette searches views, boards, processes, and diagrams
through `mod+k`. Navigation from the rail, sidebars, and palette shares one
leave guard so an unsaved source draft cannot be dropped. Document selection,
reading mode, and the active review tab live in the URL; board selection is
written to `?board=`, and `mod+s` saves an active source draft.

The board's camera, snapping, marquee queries, off-screen culling, edge routing,
and minimap projection are pure functions in `web/src/boardEngine.ts`. Each
board remembers its camera in session storage; board content and review state
stay in SQLite behind validated operations.

The PEP 517 Python package (`pyproject.toml` + `hatch_build.py`) compiles
`web/dist` when Node.js is available and bundles those static assets into both
sdist (`web/dist`) and wheels (`spec_workbench/_web_dist`). At runtime,
`resolve_web_assets()` checks `SPEC_WEB_ASSETS`, then a live development
checkout (`web/dist`), then the packaged wheel directory (`_web_dist`), so
`uv tool`, `uvx`, and `pipx` installations serve the complete web workbench
out of the box through the `spec`, `spec-workbench`, `spec-github`, and
`python -m spec_workbench` entrypoints.

## Desktop shell

The Linux-first Tauri 2 shell starts the bundled Python sidecar on an
ephemeral loopback port, waits for `spec serve --port 0 --ready-json`, and
opens the system WebView at that server origin. The server keeps enforcing
Host, Origin, token, and CSP on that origin; the shell grants no remote-origin
shell or filesystem IPC. Rust owns repository selection, native menus, external
link handling, logging, and process-group shutdown. Browser, TUI, CLI, and team
deployment continue to use the same Python engine and API.

## Board workspace

Use the Masterboard to navigate studies and link approved design snapshots.
Store local board edits in SQLite. A shared workspace uses the same operations
behind an authenticated proxy and keeps its own database. A field version
detects conflicting edits, and an operation ID makes retries safe.

A board review pins a selection and checklist. Review decisions and blocker
events belong to that snapshot. Export a review separately from Git source
revisions so a repository PR can carry the result without access to the board.
