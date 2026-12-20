# Spec Workbench

Explain how a research workflow operates, trace every implementation edit to
the modeling assumptions and process owners it touches, and produce a
deterministic review record across the CLI, web workbench, TUI, and GitHub PRs.

On top of Git-backed design locks (`design.yaml` + `design.lock.json` +
`spec/vX.Y.Z` checkpoints), Spec Workbench provides content-addressed incremental
pipeline checks (`spec repro`), collaborative sketch boards with field-level
optimistic concurrency, TLA+-verified pinned design reviews, MLflow/W&B/JSON run
evidence snapshots, metadata-only agent traces, hosted team mode via Caddy, and
a GitHub App PR gate (`spec-github`).

Boards and reviews can also live in a versioned object store: immutable
content-addressed snapshots behind a small SQLite catalog, served through the
same workspace operations, with `spec store` snapshot, branch, merge, sync, and
garbage-collection commands and an S3-compatible backend for shared deployments.
The legacy SQLite store stays the default until a workspace is migrated.

Everything runs from one `spec` CLI and one loopback server (`spec serve`): the
browser workbench, the OpenTUI client, and scripted CI workflows share the same
store semantics and report schemas.


The open-source product page lives at [`docs/index.html`](docs/index.html) and
publishes to GitHub Pages at
<https://rafifmalikdzaki.github.io/spec-workbench/> through
[`.github/workflows/pages.yml`](.github/workflows/pages.yml) when Pages is set
to deploy from GitHub Actions.

---

## Why Spec Workbench? (Four-Tool Convergence)

Research engineering teams typically split design diagrams, pipeline orchestration,
experiment tracking, and agent observability across four disconnected tools.
Spec Workbench unifies those four roles into one local-first, Git- and SQLite-backed
workspace with zero external cloud dependencies:

```mermaid
flowchart TB
    subgraph Roles["Four Roles in One Local-First Workbench"]
        LC["Lucidchart Role<br/>Spatial Boards, Auto-Layout ('Tidy'),<br/>DAG-to-Board Import & Live Artifact Badges"]
        DG["DAG Engine Role<br/>Topological Process Graph, Critical Path,<br/>Subgraph Slicing (--upstream / --downstream)"]
        DV["DVC Role<br/>design.yaml + design.lock.json,<br/>Granular Repro Cache & spec exp Matrix"]
        LS["LangSmith Role<br/>Metadata-Safe Span Waterfalls,<br/>Span Metrics/Attributes & Trace Diffing"]
    end
    LC <-->|"artifact:&lt;id&gt; links &<br/>pinned review snapshots"| DG
    DG <-->|"SHA-256 stage fingerprints &<br/>component drift reasons"| DV
    DV <-->|"validation spans &<br/>impact digest binding"| LS
```

| Capability Pillar | Inspired By | What Spec Workbench Provides |
| --- | --- | --- |
| **Collaborative Spatial Canvas & Review** | **Lucidchart** | Masterboard + Study canvases (`note`, `card`, `mermaid`, `frame`, `link`) on an in-house Canvas 2D engine with shape-bound connectors and DOM overlays, per-field optimistic CAS (TLA+ verified), one-click topological auto-layout (`spec board layout` / **Tidy**), one-click **Import pipeline** (`spec board populate-dag`), frame camera fit, live `artifact:<id>` health badges, and multi-reviewer pinned design reviews |
| **Dependency Graph & Impact Propagation** | **DAG Engines** | Top-to-bottom layered DAG (`spec dag` in ASCII, Mermaid, DOT, and interactive SVG), critical-path calculation (by hop count or `repro.json` stage duration), subgraph slicing (`--upstream`, `--downstream`, `--only-affected` / **Affected subgraph** toggle), and cycle-safe back-edge rendering |
| **Reproducible Pipelines & Experiment Matrix** | **DVC** | `design.yaml` manifest + `design.lock.json` SHA-256 lockfile, content-addressed incremental stage runner (`spec repro`) with component-level drift explanations (`doc changed`, `diagrams changed`, `code changed`, `upstream changed`), and multi-run experiment comparison matrices (`spec exp show` / `spec evidence table` + web **Experiment comparison** matrix) |
| **Privacy-Preserving Agent & Run Observability** | **LangSmith** | Hierarchical span waterfall (`handoff`, `model`, `tool`, `validation`, `retry`, `result`), metadata-safe numeric span `metrics` and label-validated `attributes` (strictly blocking raw prompts/PII), trace rollup summaries, and side-by-side latency & status diffing (`spec trace list|show|diff` + web **Trace comparison**) |

---

## Visual tour

The workbench separates **Library**, **Pipeline**, and **Board** so repository
files and exploratory sketches never disagree:

| Surface | Owns | Editable | Purpose |
| --- | --- | --- | --- |
| **Board** | Freeform cards, Mermaid notes, wires, threads, pinned review snapshots | Yes (SQLite) | Sketch hypotheses, link studies, discuss changes, run formal review sign-off |
| **Library** | Reading-room landing page: research-protocol card, read-only Pipeline DAG, process grid, and a diagram grid with lazy-rendered live Mermaid thumbnails | No | Search processes & diagrams and inspect review status at a glance |
| **Pipeline** | Top-to-bottom dependency DAG derived from `depends_on` | Export only | Inspect upstream/downstream impact and export `docs/design/pipeline.mmd` |
| **Document view** | One registered Markdown or Mermaid record (`Read` / `Edit` modes, remembered in the URL) | Save source / disposition / checkpoint | Inspect live diffs, blame, stack versions, evidence tables, and trace waterfalls |

### Collaborative Masterboard and Study Board Reviews

The **Masterboard** coordinates independent study boards and frames architectural
rules across projects, while each **Study board** combines process cards,
embedded Mermaid diagrams, dependency wires, threaded discussions, and the
**Design review** drawer (`Pinned -> Judging -> Blockers -> Sign-off`). Cards
included in a pinned snapshot carry clickable `"In review"` / `"Blocked"` status
badges that open the review, without locking unpinned notes. The inspector's
**Activity** feed reports what actually changed — the kind, the item, and, for an
edit, which fields moved. A persistent left rail switches between Boards and the
reading room, while the workspace sidebar lists every board beside the canvas.
Press `Ctrl/Cmd+K` to open the workspace command palette for views, boards,
processes, and diagrams. The canvas fills the main pane with floating tool,
view, zoom, and minimap islands: drag any card to move the selection,
marquee-select on empty canvas, duplicate with `Ctrl/Cmd+D`, snap to an 8px
grid, pan with Space-drag or two-finger scroll, zoom with `Ctrl/Cmd` plus
scroll, and drag the minimap to recentre. Use `Ctrl/Cmd+F` to find and centre a
card by title or text.
Connectors are drawn on the canvas and bind to card edges: drag from a port in
Connect mode to link two cards, and wires follow their endpoints as cards move.
The canvas is an in-house Canvas 2D engine (scene graph, renderer, hit testing,
pointer controller under `web/src/canvas/`) with DOM overlays for rich card
bodies, Mermaid diagrams, badges, and reference links.

![Masterboard connecting study canvases](docs/screenshots/masterboard.png)

![Study board with embedded Mermaid card and open Design Review drawer](docs/screenshots/study-board-review.png)

### Reading Room: Library, Pipeline DAG, and Document Views

Opening **Design & Git** (`/?view=design`) lands on the **Library**. The shared
left rail sits beside a paper navigation sidebar, an overview hero with pastel
mosaic art, four clickable overview KPI cards, a **Research protocol** card, a
read-only, clickable top-to-bottom **Pipeline** DAG (highlighting affected and
review-needed stages), a process card grid and a diagram grid with lazy-rendered
live Mermaid thumbnails. Opening a document switches to `Read` / `Edit` modes
(the choice is kept in the URL);
`Read` hides the source editor and centres the document. The active review tab
stays in the URL, `Ctrl/Cmd+S` saves an active draft, and `Ctrl/Cmd+K` searches
the workspace from any surface.

![Reading room Library and top-to-bottom Pipeline DAG](docs/screenshots/library-pipeline.png)

Selecting any diagram opens side-by-side Mermaid editing and live SVG rendering
with impacted nodes highlighted automatically. Switching across the six
document tabs surfaces transitive **Impact** (with recorded vs pending
dispositions), **History** (a real diff view — unified/split toggle, word-level
change marks, `+N`/`−N` chips, Next/Previous change navigation, `#L` line anchors,
and grouped `git blame`), **Evidence** (structured JSON/MLflow/W&B run tables),
and **Traces** (a span waterfall on a shared time axis, with nested rows and a
selected-span detail card).

| Diagram editor & impacted nodes | Transitive design impact & dispositions |
| --- | --- |
| ![Document diagram preview](docs/screenshots/document-diagram.png) | ![Design impact tab](docs/screenshots/impact-review.png) |

| Unified source diff & Git blame | Evidence snapshots & agent span waterfall |
| --- | --- |
| ![History diff and blame tab](docs/screenshots/history-diff.png) | ![Run evidence tab](docs/screenshots/evidence.png) |

![Agent and repro span waterfall in Traces tab](docs/screenshots/traces.png)

---

## Quick start

### Option A: Install as a CLI & web workbench tool (`uv` or `pipx`)

Install `spec-workbench` into an isolated environment with `uv` or `pipx`
(exposes `spec`, `spec-workbench`, and `spec-github` globally, including
bundled web UI assets when built with Node.js / installed from a release wheel):

```sh
# Install globally with uv (from a local checkout or Git repository)
uv tool install .
uv tool install git+https://github.com/rafifmalikdzaki/spec-workbench

# Run ephemeral without global installation
uvx spec-workbench --version
uvx --from git+https://github.com/rafifmalikdzaki/spec-workbench spec-workbench doctor

# Or install / run with pipx
pipx install .
pipx install "spec-workbench[all] @ git+https://github.com/rafifmalikdzaki/spec-workbench"
pipx run --spec . spec-workbench --version
```

Optional extras install tracker and GitHub App dependencies: `[mlflow]`,
`[wandb]`, `[trackers]` (both MLflow and W&B), `[github]`, or `[all]`. Build a
standalone sdist and wheel with bundled `web/dist` static assets using:

```sh
just package    # runs npm --prefix web run build && SPEC_REQUIRE_WEB_ASSETS=1 uv build --clear
```

### Option B: Docker Compose (containerized trial)

Requires Docker with the Compose plugin:

```sh
./workbench up
```

Open <http://127.0.0.1:8790>. The wrapper mounts your checkout into `/workspace`
keeping the SQLite database in `.spec-workbench/boards.sqlite3`.

```sh
./workbench spec board list     # inspect boards from the CLI
./workbench tui v0.1.0          # launch the OpenTUI terminal client
./workbench down                # stop containers (preserves workspace state)
```

Pass `SPEC_WORKSPACE=/abs/path/to/study` to target another repository, or
`WORKBENCH_PORT=18790` to bind another port. See [Container setup](docs/containers.md)
for team HTTPS deployment and the optional tracker / GitHub App profiles.

### Option C: Native development toolchain (`uv`, Node.js 22, Bun 1.4+)

```sh
uv sync --locked
npm --prefix web ci
npm --prefix web run build
(cd tui && bun install --frozen-lockfile)
uv run spec doctor
uv run spec serve --port 8790
```

Open <http://127.0.0.1:8790>, or start the terminal UI against a baseline ref
with `(cd tui && bun run start v0.1.0)`.

---

## Architecture & data model

```mermaid
flowchart LR
    subgraph clients
        web["Web app<br/>React 19 + Vite 8 + ui-sdk"]
        tui["TUI<br/>Bun + OpenTUI 0.9"]
        cli["spec CLI<br/>Git + DVC workflow"]
    end
    subgraph local["Local mode (127.0.0.1)"]
        server["spec serve<br/>ThreadingHTTPServer + CSP"]
        boards[("boards.sqlite3<br/>.spec-workbench/")]
        repro[("repro.json + traces/<br/>.spec-workbench/")]
        git[("Git study repo<br/>design.yaml, design.lock.json,<br/>spec/vX.Y.Z tags, reports/evidence/")]
    end
    subgraph team["Team mode"]
        caddy["Caddy 2.10<br/>TLS + Basic Auth + roles"]
        shared[("team.sqlite3<br/>shared board")]
        gh["spec-github<br/>HMAC webhooks + check runs"]
    end
    web --> server
    tui --> server
    cli --> server
    cli --> git
    cli --> repro
    server --> boards
    server --> git
    caddy --> shared
    caddy --> gh
```

- **Design history (`design.yaml`, `design.lock.json`, `spec/vX.Y.Z`):**
  `design.yaml` maps processes (`input`, `preprocessing`, `modeling`, `loss`,
  `architecture`, `metrics`, `analysis`), implementation globs, owners,
  acceptance checks, Mermaid diagrams, and `depends_on` edges. `spec lock`
  records exact SHA-256 hashes of every registered document and watched code
  path. `spec checkpoint approve vX.Y.Z` creates an annotated Git tag only
  when committed design sources and lock match byte-for-byte.
- **Boards (`boards.sqlite3`):** Atomic SQLite (`BEGIN IMMEDIATE`) state store
  supporting five entity kinds (`note`, `card`, `mermaid`, `frame`, `link`),
  per-field optimistic version checks (so disjoint concurrent edits merge
  cleanly), non-resurrectable retired IDs, and idempotent `--op-id` receipts.
- **Versioned object store (opt-in, `.spec-workbench/store/`):** `spec store
  migrate` writes immutable SHA-256-addressed objects (`objects/sha256/…`)
  plus a small transactional catalog (`catalog.sqlite3`) holding refs,
  operation receipts, branch-scoped change history, and indexes. Scene
  snapshots are a manifest object plus one content-addressed part per board
  key, so revision, field versions, retired IDs, links, and threads stay data.
  When `catalog.sqlite3` exists in the store, `spec serve` and the board CLI
  serve boards and reviews from it automatically and leave the legacy database
  untouched as the rollback copy. The same object-store interface runs on
  S3-compatible storage. Decisions and limits:
  [ADR 0005](docs/adr/0005-hybrid-catalog-object-store.md),
  [ADR 0006](docs/adr/0006-canvas-engine-and-shell.md), and the
  [redesign contract](docs/redesign.md).
- **Pinned design reviews:** Snapshot selected cards, wires, unresolved
  threads, artifact hashes, and checklists into a content-addressed digest,
  requiring independent reviewer checklist verification and owner-responded /
  peer-resolved blockers before sign-off.
- **Security boundaries:** `ThreadingHTTPServer` validates repository paths
  against traversal (`..`, `.git`, symlinks), enforces `X-Workbench-Token` +
  origin checks on writes, serves strict `default-src 'self'` CSP headers, and
  authenticates team proxies via constant-time `X-Workbench-Proxy-Key`
  verification.

---

## Git- & DVC-inspired CLI guide

Every local study command works either inside the current repository or against
another study repository with `--root /path/to/study`:

```sh
spec init|lock|inventory           # scaffold design records, write lock, list processes
spec status [--lock] [--exit-code] # impact summary or lock freshness check
spec diff [--stat] [--exit-code]   # unified diff or +N/-N line counts
spec log [--limit N]               # checkpoint tags, revisions, and lock state
spec blame ARTIFACT [--at REF]     # grouped Git blame attribution
spec show ARTIFACT [--at REF] [--open]
spec edit ARTIFACT [--stdin]       # hash-checked source edits
spec open TARGET [--export] [--wait]
spec dag [PROCESS ...] [--from REF] [--format ascii|mermaid|dot] [--upstream] [--downstream] [--only-affected] [--export] [--open]
spec repro [PROCESS ...] [--dry-run] [--force] [--single-item] [--downstream] [--keep-going]
spec verify [--from REF] [--to REF] [--run-checks] [--all-evidence]
spec stage PROCESS [--add-code ...] [--add-check ...] [--add-dep ...] [--add-evidence ...] [--lock]
spec disposition PROCESS REASON [--from REF]
spec checkpoint list | approve vX.Y.Z [--commit SHA]
spec stack [--from REF]            # resolved pyproject/uv.lock/package.json/bun.lock inventory
spec context [--from REF]          # scoped JSON context bundle
spec handoff --from vA.B.C --to vX.Y.Z
spec evidence json|mlflow|wandb|list|table|show|diff ...
spec exp show|table|list|diff [--class ...] [--provider ...] [--metric ...] [--param ...] [--sort-by ...] [--baseline ...]
spec agent-start | propose FILE | trace [FILE | list | show ID | diff LEFT RIGHT]
spec board list|new|show|add|edit|connect|disconnect|rm|layout|populate-dag|comment|reply|resolve|history|export|import|push|pull ...
spec review open|list|show|judge|block|respond|resolve|comment|approve|export|apply ...
spec store migrate --from DB --to DIR [--dry-run]  # offline migration into a versioned store
spec store verify --to DIR                          # re-check a migrated store's objects and digests
spec store snapshot --to DIR -m MSG | log --to DIR [--limit N] | show DIGEST
spec store branch create|list|switch NAME --to DIR
spec store restore DIGEST BOARD_ID --to DIR         # repoint one board at a pinned snapshot
spec store merge BRANCH --to DIR                    # three-way merge; conflicts abort with no writes
spec store sync --from SOURCE --to DESTINATION      # copy missing objects/refs between local stores
spec store gc --to DIR [--dry-run] [--grace-seconds N]
spec config list|get|set|unset [--global]
spec doctor                        # verify git, manifest, lock, board DB, display, editor
spec completion bash|zsh|fish      # shell completion scripts
```

Note that global options (`--root`, `--server`, `--identity`, `--board-db`) go
before the subcommand, while output flags (`--json`, `--human`, `--no-color`)
work anywhere.

### Automatic baseline resolution and exit codes

When `--from` is omitted on comparison commands (`status`, `diff`, `context`,
`dag`, `disposition`, `verify`, `agent-start`), the CLI resolves the baseline in
order:

1. Explicit `--from REF` flag
2. `SPEC_BASE` environment variable
3. Repo or global `spec config` value for `base`
4. Latest annotated `spec/v*` tag (sorted by version)
5. `HEAD`

Exit codes let scripts and CI treat checks as hard gates:
- `0`: clean / passed
- `1`: invalid arguments, missing repository/lock, or execution error
- `2`: detected design drift (with `--exit-code`) or verification failure (`spec verify` / `spec repro` / `spec doctor`)

### Pipeline DAG and automatic Mermaid display opener

`spec dag` shares the exact dependency depth algorithm as the web **Pipeline**
and supports ASCII, Mermaid, DOT, file export (`docs/design/pipeline.mmd`), and
interactive previewing:

```sh
uv run spec dag --format ascii                          # status-annotated rows + critical path
uv run spec dag modeling --upstream                     # slice DAG to upstream ancestors of modeling
uv run spec dag preprocessing --downstream              # slice DAG to downstream dependents
uv run spec dag --only-affected                         # slice DAG to affected processes only
uv run spec dag --format mermaid --open                 # render preview & auto-open in Mermaid editor
uv run spec open study-activity                         # open any Markdown/Mermaid artifact or `pipeline`
```

When `--open` is requested (on `spec dag --open`, `spec open`, or `spec show --open`)
and `DISPLAY` or `WAYLAND_DISPLAY` is set, Spec Workbench searches for an editor
that can preview Mermaid diagrams in priority order:
1. `SPEC_MERMAID_EDITOR` environment variable
2. `mermaid_editor` configured via `spec config set --global mermaid_editor ...`
3. Installed Mermaid-capable GUI editors (`code`, `cursor`, `codium`, `antigravity`, `zed`, `typora`, `marktext`, `kate`)
4. System default opener (`xdg-open` on Linux, `open` on macOS)
5. Terminal `$VISUAL` / `$EDITOR` fallback in headless shells

Run `uv run spec doctor` to see which display and Mermaid editor were detected on
your machine.

### Incremental stage checks (`spec repro`) and verification gate (`spec verify`)

Each process stage receives a transitive SHA-256 fingerprint combining its
`design.yaml` definition, Markdown design document, linked Mermaid diagrams,
mapped `code` and `required_evidence` bytes, and all upstream dependencies'
fingerprints:

```sh
uv run spec repro --dry-run                 # preview [WOULD RUN] vs [WOULD SKIP]
uv run spec repro                           # run only stale stages in topological order
uv run spec repro modeling                  # run upstream closure through modeling
uv run spec repro input --single-item       # run only input
uv run spec repro input --downstream        # run input and downstream dependents
uv run spec verify --run-checks             # enforce fresh lock + headings + dispositions + evidence + repro
```

Passed runs cache results and component hashes (`doc`, `diagrams`, `files`,
`upstream`) in `.spec-workbench/repro.json` and emit an execution trace in
`.spec-workbench/traces/`. When a stage becomes stale, `spec repro` reports the
exact component that drifted (`doc changed`, `diagrams changed`,
`code changed (src/prep.py)`, or `upstream changed (preprocessing)`).

### Layered config & shell completions

```sh
uv run spec config set --global mermaid_editor code
uv run spec config set base v0.1.0
uv run spec config list
eval "$(uv run spec completion bash)"
```

---

## Collaborative boards & pinned design reviews

The local browser canvas and CLI share `.spec-workbench/boards.sqlite3`. Local
identities default to your OS username (or `--identity NAME` / `SPEC_BOARD_ACTOR`),
marked `self-attested`; hosted team identities come from your authenticating
reverse proxy (`X-Workbench-User`) and `members.json` roles (`admin`, `editor`,
`member`), marked `verified`.

```sh
# Sketch cards, connect wires, edit fields safely with per-field CAS, discuss
uv run spec board list
BOARD=$(uv run --json spec board new "Feature Leakage Study" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
uv run spec board add "$BOARD" "Clinic split" --kind card --item-id split --ref artifact:input --x 80 --y 120
uv run spec board add "$BOARD" "Train scaler" --kind card --item-id scaler --x 360 --y 120
uv run spec board edit "$BOARD" scaler --text "Fit mean and std exclusively on training clinics."
uv run spec board connect "$BOARD" split scaler --label "train clinics"
uv run spec board layout "$BOARD"                 # deterministic topological auto-layout ("Tidy")
uv run spec board populate-dag "$BOARD"           # materialize design.yaml stages & edges onto the board
uv run spec board comment "$BOARD" scaler "Confirm zero-variance fallback handling."
uv run spec board history "$BOARD"

# Pin snapshot and drive formal design review lifecycle
uv run spec review open "$BOARD" \
  --title "Scaler isolation sign-off" \
  --objective "Ensure held-out statistics never leak into normalization." \
  --owner author \
  --results "Verify invariance test passes under +1000 held-out perturbation." \
  --reviewer reviewer \
  --reviewer peer \
  --item split \
  --item scaler \
  --check "Held-out perturbation invariance passes"

uv run spec --identity reviewer review judge REVIEW_ID objective --pass
uv run spec --identity reviewer review block REVIEW_ID custom-1 "Add null imputation assertion." --blocker-id blk-null
uv run spec --identity author review respond REVIEW_ID blk-null "Added null assertion in src/pipeline.py."
uv run spec --identity peer review resolve REVIEW_ID blk-null "Verified in test suite."
uv run spec --identity reviewer review approve REVIEW_ID
uv run spec review export REVIEW_ID --format markdown > design-review.md
```

Sync boards between local workspaces and hosted team servers with:

```sh
uv run spec --server https://boards.example.org board push "$BOARD"
uv run spec --server https://boards.example.org board pull REMOTE_BOARD_ID
```

### Versioned store: snapshots, branches, merge, sync, and garbage collection

Migrate a local workspace once, then version its boards like Git history:

```sh
uv run spec store migrate --from .spec-workbench/boards.sqlite3 --to .spec-workbench/store
uv run spec store snapshot --to .spec-workbench/store -m "Baseline cohort"
uv run spec store log --to .spec-workbench/store
uv run spec store branch create review-split --to .spec-workbench/store
uv run spec store branch switch review-split --to .spec-workbench/store
uv run spec store merge main --to .spec-workbench/store   # three-way merge back into the current branch
uv run spec store sync --from .spec-workbench/store --to /path/to/other-store
uv run spec store gc --to .spec-workbench/store --dry-run
```

A snapshot pins every board head with its parent and branch. Switching moves
board refs only; navigation never deletes objects. Merge is field-level
three-way over the snapshot parent chain (items, links, threads, titles) and
refuses to write anything when conflicts remain. Sync copies missing objects,
snapshot rows, and ancestor-safe refs between two local stores; cursors,
change history, and receipts are not copied yet. Garbage collection reclaims
crash orphans older than its grace window and never deletes referenced
objects. Migration is offline and verified: the source database is never
mutated, and the migrated store is checked board by board (documents, change
history, review digests, receipts) before it can serve. Once migrated,
`spec serve` and the board CLI use the store automatically.

See [Boards and design reviews](docs/boards.md) and [Container setup](docs/containers.md)
for Caddy configuration and backups.

---

## Run evidence & agent handoffs

Every experiment snapshot stored under `reports/evidence/` is wrapped in a
cryptographically digest-verified `schema: 1` envelope requiring explicit
provenance labeling (`synthetic`, `diagnostic`, or `measured`):

```sh
uv run spec evidence json summary.json --class synthetic
uv run --extra mlflow spec evidence mlflow RUN_ID --class measured --metric accuracy --parameter lr
uv run --extra wandb spec evidence wandb ENTITY/PROJECT/RUN --class measured --metric f1
uv run spec evidence list
uv run spec evidence diff baseline-id candidate-id
uv run spec exp show --sort-by accuracy           # multi-run experiment comparison matrix with baseline deltas
uv run spec exp diff baseline-id candidate-id
```

During PR verification (`spec verify` or `spec-github`), `validate_evidence`
checks that the snapshot's recorded `provenance.commit` is an ancestor of the
target head and that the mapped process implementation bytes match that commit.

Autonomous agents can participate cleanly without exposing raw prompts or chain
of thought:
1. Run `spec agent-start --from v0.1.0 --json` to receive scoped diffs, checks,
   and a fresh `trace_id`.
2. Record custom tool/validation spans with `spec_workbench.evidence.Trace`
   (including finite numeric `metrics` and label-safe `attributes`) or import
   traces via `spec trace trace.json`.
3. Inspect and compare traces from the CLI or web `Traces` tab:
   ```sh
   uv run spec trace list
   uv run spec trace show TRACE_ID
   uv run spec trace diff BASELINE_TRACE_ID CANDIDATE_TRACE_ID
   ```
4. Submit line-cited findings with `spec propose proposal.json`.
5. Read [Agent handoff workflow](examples/workflows/agent-handoff-workflow.md),
   the [spec-workspace skill](skills/spec-workspace/SKILL.md), and the
   [research-design skill](skills/research-design/SKILL.md).

---

## Examples directory

The [examples/](examples/README.md) directory ships four complete 7-process
studies (all metrics labeled `synthetic` or `diagnostic`, running with Python
3.12 stdlib only), board/review bundles, metadata-safe traces, and reusable
CI/local workflows:

| Path | Description | Included artifacts |
| --- | --- | --- |
| [examples/grouped-cohort-study/](examples/grouped-cohort-study/README.md) | Clinical survival concordance study | `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, `src/pipeline.py`, raw `runs/`, schema-1 JSON + MLflow evidence in `reports/evidence/`, `trace-baseline.json` + `trace-example.json`, `board/board-export.json`, `design-review.json` |
| [examples/rag-retrieval-eval/](examples/rag-retrieval-eval/README.md) | Hybrid BM25 + dense RRF retrieval benchmark | `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, `src/eval_retrieval.py`, raw `runs/`, schema-1 JSON + W&B evidence in `reports/evidence/`, `traces/trace-bm25.json` + `traces/trace-hybrid-rrf.json`, `board/board-export.json`, `board/review-proposal.json`, `board/design-review-export.md` |
| [examples/time-series-anomaly-forecast/](examples/time-series-anomaly-forecast/README.md) | Rolling-origin sensor anomaly & drift forecasting | `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, `src/forecast_eval.py` (3-run ablation: `ewma`, `ar-huber`, `kalman`), 3 schema-1 evidence snapshots in `reports/evidence/`, `traces/trace-ewma.json` + `traces/trace-kalman.json`, `board/board-export.json` |
| [examples/agent-tool-routing-bench/](examples/agent-tool-routing-bench/README.md) | Multi-agent tool-use & policy verification benchmark | `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, `src/eval_agent_router.py` (`keyword` vs `constrained` policy barrier), schema-1 JSON + W&B evidence in `reports/evidence/`, `traces/trace-keyword-router.json` + `traces/trace-constrained-router.json`, `board/board-export.json`, `board/review-proposal.json` |
| [examples/workflows/](examples/workflows/README.md) | CI & CLI automation workflows | `github-design-verify.yml`, `github-repro-and-evidence.yml`, executable `local-study-lifecycle.sh`, `board-review-lifecycle.sh`, and `multi-run-ablation-and-trace-diff.sh`, `agent-handoff-workflow.md` |
| [examples/study.py](examples/study.py) | Minimal grouped baseline | Single-file synthetic grouped classification fixture wired into the root repository's own `design.yaml` |

Run all four study pipelines and all three runnable workflow scripts right from
this checkout:

```sh
python3 examples/grouped-cohort-study/src/pipeline.py --run candidate
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run kalman
python3 examples/agent-tool-routing-bench/src/eval_agent_router.py --run constrained
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
bash examples/workflows/multi-run-ablation-and-trace-diff.sh
```

### Major Multi-Module Reference Projects ([`projects/`](projects/README.md))

For full multi-module packages where each process node in `design.yaml` maps to its own Python module under `src/<pkg>/*.py` — and where [`projects/bootstrap_repos.py`](projects/bootstrap_repos.py) materializes standalone, multi-commit Git repositories (`spec/v0.1.0` -> `spec/v0.2.0`) with pre-populated `.spec-workbench/` caches, 3-run ablation matrices, error-to-pass trace diffs, and approved Lucidchart-style board reviews — see [`projects/README.md`](projects/README.md):

| Major Project | Multi-Module Package | Domain & Verification Highlights |
| --- | --- | --- |
| **[Temporal Graph Fraud-Ring Risk Engine](projects/fraud-graph-risk-engine/README.md)** | `src/fraud_graph/{graph_builder,features,propagation,evaluate}.py` | Connected merchant-cluster isolation (`C0..C3` train vs `C4..C7` eval), causal edge filtering (`t_edge <= t`), `1/sqrt(1+deg)` retail hub damping (`precision_at_12 = 1.0`, `hub_fp_ratio = 0.0`), 3-architecture ablation (`tabular-0hop` vs `pagerank-2hop` vs `motif-gnn-2hop`) |
| **[Clinical Trial Adaptive Dosing & EWOC Controller](projects/clinical-trial-adaptive-dosing/README.md)** | `src/adaptive_dosing/{cohorts,posterior,controller,evaluate}.py` | Sequential completed-cohort boundary (`1..c-1`), Pool-Adjacent-Violators (`PAV`) isotonic toxicity estimation, EWOC `0.33` upper credible limit + single-step escalation cap (`mtd_correct = 1.0` at `D4=80mg`, `overdose_rate = 0.0`), 3-policy ablation (`3plus3` vs `greedy-utility` vs `ewoc-isotonic`) |

```sh
PYTHONPATH=src python3 projects/bootstrap_repos.py
uv run spec --root ../spec-workbench-demos/fraud-graph-risk-engine verify --from v0.1.0 --run-checks
uv run spec --root ../spec-workbench-demos/clinical-trial-adaptive-dosing verify --from v0.1.0 --run-checks
```

---

## Formal verification, testing & tech stack

Two critical SQLite state machines carry formal TLA+ specifications (verified
with TLC via the pstack `/statechart` skill) paired with always-on invariant,
seeded-sequence, and multi-threaded contention suites:

| Component | Formal model | Always-on pytest suite | Guarantees |
| --- | --- | --- | --- |
| **Design reviews** ([verify-board-reviews](skills/verify-board-reviews/SKILL.md)) | [ReviewLifecycle.tla](skills/verify-board-reviews/model/ReviewLifecycle.tla) (`6,801` distinct states) | [test_review_state_machine.py](tests/test_review_state_machine.py) | Assigned non-author reviewer only, full checklist passed, owner-responded & different-reviewer-resolved blockers, digest pinning, idempotent op receipts |
| **Collaborative boards** ([verify-boards](skills/verify-boards/SKILL.md)) | [BoardLifecycle.tla](skills/verify-boards/model/BoardLifecycle.tla) (`3,395` distinct states) | [test_board_state_machine.py](tests/test_board_state_machine.py) | Live link endpoints + incident link cascade, non-resurrectable retired IDs, anchored threads, field & board CAS, `(id, verified)` member guards, idempotent receipts, singleton master board |

### Run the full test suite

```sh
uv run pytest -q                          # Python unit, integration, and state-machine suites
uv run ruff check . && uv run ruff format --check .
npm --prefix web test                     # React + ui-sdk Vitest suite
npm --prefix web run build                # Vite production bundle
(cd tui && bun test && bun run typecheck) # OpenTUI tests and TypeScript check
```

Or via `just`:

```sh
just lint
just test
just build
```

Install local `hk` 2.13+ git hooks once per clone with `hk install` (`pre-commit`
runs Ruff formatting/linting on staged files; `pre-push` runs the fast suite).
See [CI toolchain](docs/ci/toolchain.md) and [CI failure classification](docs/ci/failure-classification.md).

Browser E2E walkthroughs with Playwright and Chromium (`/usr/bin/chromium`):

```sh
PYTHONPATH="$PWD/src" uv run --no-project --with playwright --with pyyaml python tests/browser_walkthrough.py
PYTHONPATH="$PWD/src" uv run --no-project --with playwright --with pyyaml python tests/board_browser_walkthrough.py
```

Container smoke checks (local UI, CLI persistence across restarts, TUI/tracker
images, team HTTPS via Caddy, and signed GitHub App webhook delivery):

```sh
sh tests/container_smoke.sh
```

### Tech stack

| Layer | Technology |
| --- | --- |
| Core & CLI | Python 3.12, stdlib `sqlite3`, `ThreadingHTTPServer`, content-addressed object store (filesystem + S3-compatible, standard-library SigV4 signing), PyYAML, Hatchling build, `uv` lock |
| Web frontend | React 19, TypeScript, Vite 8, Vitest 5, `@ui-sdk/core` + `@ui-sdk/react`, in-house Canvas 2D engine (`web/src/canvas/`), Mermaid 12, `react-markdown`, `react-diff-view` |
| Terminal client | Bun 1.4, OpenTUI 0.9 (`@opentui/core`, `@opentui/react`), React 19 |
| Trackers & PR gate | Optional extras `mlflow-skinny`, `wandb`, `PyJWT[crypto]` (`spec-github`) |
| Containers | Docker Compose, multi-stage `Dockerfile`, Caddy 2.10 reverse proxy |
| Verification | TLA+ (`tla2tools`), TLC via `/statechart`, `pytest`, `ruff`, Playwright |

---

## Repository layout

```text
src/spec_workbench/   CLI, loopback server, design lock, pipeline DAG, incremental repro,
                      boards, pure board domain, workspace/review services, object-store
                      catalog, migration, versioning, sync, GC, evidence trackers,
                      traces, GitHub App
web/                  React + Vite + ui-sdk web workbench, in-house Canvas 2D engine
                      (`web/src/canvas/`), and Mermaid rendering
tui/                  Bun + OpenTUI terminal dashboard
examples/             Compact single-script study examples, Markdown specs, evidence, workflows
projects/             Two major multi-module reference projects + standalone Git repo generator
skills/               Agent skills: spec-workspace, research-design, verify-board-reviews, verify-boards
docs/                 Protocol, boards guide, containers guide, GitHub App setup, CI docs,
                      screenshots/, and workbench design records
containers/           Team Docker Compose stack and Caddyfile
tests/                pytest suites, state-machine property tests, Chromium walkthroughs,
                      and container smoke test
workbench             Docker Compose wrapper for the local stack
```

## Open-source & contributing guidelines

Spec Workbench is designed for open-source and public research repositories:

1. **Data & credential hygiene:** Keep raw datasets (`data/`), unreviewed run
   artifacts (`outputs/`), local SQLite state (`.spec-workbench/`), and secrets
   out of Git. Only commit digest-verified `schema: 1` evidence summaries under
   `reports/evidence/` with an explicit `classification` (`synthetic`,
   `diagnostic`, or `measured`).
2. **Design impact first:** Before making a material code or modeling change,
   check `uv run spec status` and `uv run spec dag --only-affected`. Update the
   corresponding process specification in `docs/design/`, record dispositions for
   affected stages, and refresh `design.lock.json` with `uv run spec lock`.
3. **Local hooks & fast CI:** Run `hk install` (requires `hk` 2.13+) once per
   clone to enable automatic Ruff formatting/linting on `pre-commit` and the full
   fast test suite (`just lint`, `pytest`, Vitest, and OpenTUI tests/typecheck) on
   `pre-push`.
4. **UI design system:** The web workbench follows [web/DESIGN.md](web/DESIGN.md),
   using `@ui-sdk/react` primitives, one warm paper, ink, and terracotta palette
   across the reading room and the board canvas, and a single 160ms
   state-transition curve.

## Further reading

- [Examples overview](examples/README.md) and [Major multi-module reference projects](projects/README.md)
- [Research protocol](docs/protocol.md) and [workbench design architecture](docs/design/architecture.md)
- [Boards and design reviews](docs/boards.md)
- [Redesign contract](docs/redesign.md) and
  [ADR 0005](docs/adr/0005-hybrid-catalog-object-store.md) /
  [ADR 0006](docs/adr/0006-canvas-engine-and-shell.md) for the object-store
  storage and canvas-engine decisions
- [Container setup](docs/containers.md) (local and team Caddy stacks)
- [GitHub App setup](docs/github-app.md)
- [Agent handoff workflow](examples/workflows/agent-handoff-workflow.md)
