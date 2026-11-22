# Spec Workbench

Explain how a research workflow works, see which assumptions an implementation
change touches, and give process owners a concrete review record. On top of
that core, the workbench ships collaborative sketch boards with pinned design
reviews, a hosted team mode, a GitHub App PR check, and evidence trackers.

Everything runs from one `spec` CLI and one loopback server; the browser app,
the terminal client, and the CLI share the same operations.

## Quick start

With Docker and Docker Compose installed, run from the checkout:

```sh
./workbench up
```

Open <http://127.0.0.1:8790>. The Masterboard uses the checkout's local
SQLite workspace. Use `./workbench spec board list` for the CLI,
`./workbench tui v0.1.0` for the terminal view, and `./workbench down`
to stop. Set `SPEC_WORKSPACE=/absolute/path/to/study` to use a different
workspace. Shared hosting, the GitHub App, and tracker commands are described
in [Container setup](docs/containers.md).

For a native install with uv, Node.js 22, and Bun:

```sh
uv sync --locked
npm --prefix web ci
npm --prefix web run build
(cd tui && bun install --frozen-lockfile)
uv run spec serve
```

Open <http://127.0.0.1:8790>. Run the terminal view with
`(cd tui && bun run start v0.1.0)`.

## Tech stack

| Layer | Technology |
| --- | --- |
| Language | Python 3.12 |
| Python packages | uv with `uv.lock`, Hatchling build, PyYAML |
| Python tests and lint | pytest, Ruff (lint + format), Just task runner |
| Server | stdlib `ThreadingHTTPServer`, stdlib `sqlite3` |
| Web app | React 19, TypeScript, Vite 8, Vitest 5, `@ui-sdk/core` + `@ui-sdk/react`, Mermaid 12, react-markdown |
| Terminal client | Bun 1.4, OpenTUI 0.9 (`@opentui/core`, `@opentui/react`), React 19 |
| Containers | Docker + Compose, multi-stage `Dockerfile`, Caddy 2.10 for team HTTPS and basic auth |
| Evidence trackers | `mlflow-skinny` and `wandb` optional extras (`spec evidence`) |
| GitHub App | `PyJWT[crypto]` optional extra (`spec-github`), HMAC-signed webhooks |
| Formal verification | TLA+ model in `skills/verify-board-reviews/model`, checked with TLC via the pstack `/statechart` skill |

## Architecture

```mermaid
flowchart LR
    subgraph clients
        web["Web app<br/>React + Vite + ui-sdk"]
        tui["TUI<br/>Bun + OpenTUI"]
        cli["spec CLI"]
    end
    subgraph local["Local mode"]
        server["spec serve<br/>loopback ThreadingHTTPServer"]
        boards[("boards.sqlite3<br/>.spec-workbench/")]
        git[("study Git repo<br/>design.yaml, design.lock.json,<br/>spec/vX.Y.Z tags")]
    end
    subgraph team["Team mode"]
        caddy["Caddy<br/>TLS + basic auth + roles"]
        shared[("team.sqlite3<br/>shared board")]
        gh["spec-github<br/>signed webhooks"]
    end
    web --> server
    tui --> server
    cli --> server
    cli --> git
    server --> boards
    server --> git
    caddy --> shared
    caddy --> gh
```

- **Design history** lives in the study's Git repo: `design.yaml` declares
  artifacts, dependency links, and acceptance checks; `spec lock` writes
  `design.lock.json` with SHA-256 hashes of the exact source bytes; a custom
  version is an annotated `spec/vX.Y.Z` tag; `spec checkpoint approve` verifies
  the committed lock against the exact commit under review.
- **Boards** are a SQLite store with atomic per-field edits, versioned
  patches, and idempotent operation IDs. Local mode keeps the database in
  `.spec-workbench/`; team mode runs the same server behind Caddy with a
  members file for roles and a shared proxy key for verified identities.
- **Design reviews** pin a board snapshot (items, links, thread state,
  reference hashes, checklist) and run a state machine: reviewers judge the
  checklist, the owner responds to blockers, a different reviewer resolves
  them, and only then can a reviewer approve. The lifecycle is model-checked
  with TLA+ and guarded by invariant tests; see
  [verify-board-reviews](skills/verify-board-reviews/SKILL.md).
- **Server** validates repository paths, requires a session token for writes,
  and serves the compiled web app. Stale saves are rejected by expected hash.
- **GitHub App** (`spec-github`) verifies webhook signatures and applies the
  digest-bound sign-off check on PRs; see [GitHub App setup](docs/github-app.md).

## CLI reference

```sh
spec init|lock|inventory          # scaffold a study and lock its design
spec status [--lock] [--exit-code] # compare working tree vs tag, HEAD, or lock
spec diff [--stat] [--exit-code]  # unified diff or +N/-N line stats
spec dag [--format ascii|mermaid|dot] [--export] [--open]
spec repro [PROCESS ...]          # incremental stage checks (alias: check)
spec verify [--run-checks]        # lock, headings, dispositions, and evidence gate
spec stage PROCESS ...            # edit code, checks, or depends_on in design.yaml
spec show|open|edit ARTIFACT      # read at any ref, launch editor, or edit safely
spec checkpoint approve vX.Y.Z [--commit SHA]
spec log|blame|stack|context|handoff|propose|disposition
spec evidence mlflow|wandb|json|list|show|diff ...
spec config get|set|unset|list    # layered local and global defaults
spec doctor                       # check repo, lock, database, display, and editor
spec completion bash|zsh|fish     # shell completions
spec serve                        # loopback server for web and TUI
spec board ...                    # new, list, show, add, edit, connect, disconnect,
                                  # rm, comment, reply, resolve, rename, push, pull,
                                  # apply, context, history, export, import
spec review ...                   # open, list, show, judge, block, respond, resolve,
                                  # comment, approve, apply, export
spec trace ...                    # import agent traces
spec agent-start                  # brief for a coding agent session
```

Global options: `--root` selects the study repository, `--server` targets a
shared board origin, `--identity` sets a local self-attested board identity,
`--board-db` overrides the board database path, `--json` emits JSON everywhere,
`--human` forces formatted tables on pipes, and `--no-color` disables ANSI color.

Exit codes: `0` means clean or passed, `1` means an execution or validation
error, and `2` means verification failure or drift under `--exit-code`.

When `--from` is omitted, comparison commands use `SPEC_BASE` or configured `base`,
then the latest `spec/v*` tag, then `HEAD`. When `DISPLAY` or `WAYLAND_DISPLAY` is
present, `spec open`, `spec dag --open`, and `spec show --open` launch
`SPEC_MERMAID_EDITOR`, configured `mermaid_editor`, an installed GUI Mermaid
editor (`code`, `cursor`, `codium`, `antigravity`, `zed`, `typora`, `marktext`,
`kate`), or `xdg-open`/`open`, falling back to terminal editors in headless shells.

## Adopt it in a study

Run `uv run spec --root /path/to/study init --owner OWNER --backup BACKUP` from
this checkout. The study must already be a Git repository. The scaffold
preserves an existing research protocol. Fill in the seven process sections,
link implementation paths and acceptance checks in `design.yaml`, then generate
the first lock and commit the protocol, design sources and lock together. Run
the same CLI with `--root /path/to/study` for all study operations.

```sh
uv run spec lock
uv run spec checkpoint approve v0.1.0 --commit "$(git rev-parse HEAD)"
uv run spec status --from v0.1.0
uv run spec diff --from v0.1.0
uv run spec blame preprocessing --at v0.1.0
uv run spec stack --json
```

`--from` accepts a named checkpoint or an exact Git revision. In a PR use
`git merge-base origin/main HEAD` as the baseline, or the actual target
branch if it differs. Process owners explain decisions and verify the checks.
File paths are exact paths or `directory/**`. Put research code covered by no
process under a declared watch path so it gets routed to the design lead.

The lock hashes source bytes and named implementation inputs. Leave the
generated lock and disposition file out of mappings. Record dispositions after
the final content changes. Tag only a reviewed, committed design revision.
`spec handoff --from v0.1.0 --to v0.2.0` exports the scoped brief for that
revision pair.

## Boards and design reviews

See [Boards and design reviews](docs/boards.md) for the everyday workflow: the
Masterboard, study boards, the free-roam canvas (notes, cards, Mermaid,
frames, links), atomic edits with operation IDs, and pinned design reviews
with role-based sign-off. Quick tour:

```sh
uv run spec board list
uv run spec board new "Study A"
uv run spec board add BOARD_ID "Cohort selection" --kind card --item-id cohort
uv run spec board comment BOARD_ID cohort "Record why each group is held out."
uv run spec review open BOARD_ID proposal.json
uv run spec review export REVIEW_ID --format markdown
```

For team hosting, run the board behind Caddy over HTTPS with a members file;
see [Container setup](docs/containers.md).

## Connect an agent and evidence

Copy the [research-design skill](skills/research-design/SKILL.md) into your
agent's configured skills directory or invoke it from this checkout. The
agent uses `spec agent-start` and `spec propose`; no model provider is
configured by the workbench. Instrumented runners can use
`spec_workbench.evidence.Trace` with nested `span` calls, or import a trace
using `spec trace path/to/trace.json`. Uninstrumented handoffs show missing
intermediate steps explicitly.

```sh
uv run --extra mlflow spec evidence mlflow RUN_ID --class measured --metric accuracy
uv run --extra wandb spec evidence wandb ENTITY/PROJECT/RUN --class measured --metric accuracy
uv run spec evidence json summary.json --class synthetic
```

Generic JSON uses `id`, `status`, `metrics`, `parameters`, `commit`, `config`,
`data`, `checkpoint`, `environment`, and `source`. Only the ID is mandatory.
For trackers, supply `spec.commit`, `spec.config`, `spec.data`,
`spec.checkpoint`, and optional JSON `spec.environment` as MLflow tags or W&B
config keys. Import only shareable metrics and parameters. Commit reviewed
snapshots under `reports/evidence` and reference them only where a process
requires evidence. The check compares that run's source commit and the
process's mapped implementation bytes to the reviewed revision.

## Testing and verification

```sh
just lint    # ruff check + format
just test    # pytest, web Vitest, TUI bun test
just build   # web production build + TUI typecheck
```

Install the git hooks once per clone with `hk install` (hk 2.13+): pre-commit
formats and lints staged Python files, pre-push runs the fast suite above.
CI runs the same checks in parallel jobs; see [CI toolchain](docs/ci/toolchain.md)
and [failure classification](docs/ci/failure-classification.md). CI timing audits live in [docs/ci](docs/ci/); items needing accounts or plan upgrades are in [docs/ci/escalation.md](docs/ci/escalation.md).

That runs 39 Python tests, the web suite, and the TUI suite; CI
([workflow](.github/workflows/test.yml)) runs the same on every push and PR.
End-to-end container checks:

```sh
sh tests/container_smoke.sh   # builds the images, verifies local and team stacks
```

The smoke test covers the local UI and asset serving, CLI persistence across
restarts, the TUI and tracker images, and the team stack: HTTPS through Caddy,
basic-auth roles, shared-board persistence, and a signed GitHub webhook ping.

The review lifecycle has a TLA+ model and invariant tests; run
`uv run pytest tests/test_review_state_machine.py -q`, and for deeper order
exploration read `skills/verify-board-reviews/SKILL.md`.

To rerun the Chromium walkthrough with the Linux Chromium executable installed,
build the web client and run:

```sh
PYTHONPATH="$PWD/src" uv run --no-project --with playwright --with pyyaml python tests/browser_walkthrough.py
```

## Repository layout

```text
src/spec_workbench/   CLI, server, design lock, boards, reviews, evidence, GitHub App
web/                  React web app (Vite, ui-sdk, Mermaid)
tui/                  OpenTUI terminal client (Bun)
containers/           team Compose stack, Caddyfile, env example
skills/               agent skills: research-design, verify-board-reviews
docs/                 protocol, boards, containers, GitHub App, handover, design/
tests/                pytest suites, browser walkthrough, container smoke test
workbench             Docker wrapper script for the local stack
compose.yaml          local stack: workbench, tui, trackers
Dockerfile            multi-stage image: web, python, trackers, tui, workbench
```

## Docs

- [Research protocol](docs/protocol.md) and [handover](docs/HANDOVER.md)
- [Boards and design reviews](docs/boards.md)
- [Container setup](docs/containers.md) (local and team stacks)
- [GitHub App setup](docs/github-app.md)
- [Design sources and diagrams](docs/design/)
