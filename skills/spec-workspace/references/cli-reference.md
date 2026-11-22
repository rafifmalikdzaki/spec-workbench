# Spec CLI Reference

## Global Options (place before subcommand)

- `--root PATH` — Target study repository root (default: `.`).
- `--server URL` — Shared HTTPS board origin (or local `http://127.0.0.1:PORT`).
- `--identity ID` — Self-attested local actor identity for board and review operations.
- `--board-db PATH` — Custom SQLite database path (default: `<root>/.spec-workbench/boards.sqlite3`).

## Common Output Flags (place anywhere)

- `--json` — Emit deterministic canonical JSON output.
- `--human` — Force human-formatted tables even when `stdout` is not a TTY.
- `--no-color` — Disable ANSI color codes (also respects `NO_COLOR=1` and `spec config set color never`).

## Exit Codes

| Code | Meaning | Triggered by |
| --- | --- | --- |
| `0` | Clean / Passed | Normal completion, fresh lock, or passing verification gate |
| `1` | Operational / Validation Error | Malformed arguments, missing manifest/artifact, CAS conflict, or invalid schema |
| `2` | Drift or Gate Failure | `spec status --exit-code`, `spec diff --exit-code`, `spec verify`, `spec repro`, or `spec doctor` when checks fail |

## Subcommand Summary

| Subcommand | Purpose | Key Flags |
| --- | --- | --- |
| `spec init` | Scaffold `design.yaml`, `docs/protocol.md`, 7 process docs, and 4 Mermaid diagrams | `--owner`, `--backup` |
| `spec lock` | Write SHA-256 content hashes to `design.lock.json` | — |
| `spec inventory` | List all registered processes, owners, dependencies, and diagrams | — |
| `spec status` | Compare working tree against baseline ref or verify lock freshness | `--from`, `--to`, `--lock`, `--exit-code` |
| `spec diff` | Unified source diff or diffstat across registered design records | `--from`, `--to`, `--artifact`, `--stat`, `--exit-code` |
| `spec dag` | Render topological dependency graph and critical path | `[targets...]`, `--from`, `--format ascii\|mermaid\|dot`, `--upstream`, `--downstream`, `--only-affected`, `--export`, `--open`, `--force` |
| `spec repro` (`check`) | Execute stale stage checks using content-addressed fingerprints | `[processes...]`, `--dry-run`, `--force`, `--single-item`, `--downstream`, `--keep-going`, `--no-trace` |
| `spec stage` | Atomically edit a process entry in `design.yaml` | `<process>`, `--add-code`, `--rm-code`, `--add-check`, `--rm-check`, `--add-dep`, `--rm-dep`, `--add-evidence`, `--rm-evidence`, `--add-decision`, `--rm-decision`, `--owner`, `--backup`, `--lock` |
| `spec verify` | Run full local verification gate (lock + headings + dispositions + evidence + optional checks) | `--from`, `--to`, `--run-checks`, `--all-evidence` |
| `spec evidence` | Import, list, tabulate, or diff run evidence snapshots | `json\|mlflow\|wandb\|list\|table\|show\|diff` |
| `spec exp` | Multi-run experiment comparison matrix and pairwise diff | `show\|table\|list\|diff`, `--provider`, `--class`, `--metric`, `--param`, `--sort-by`, `--baseline` |
| `spec trace` | Ingest, list, inspect, or diff metadata-safe agent and repro traces | `[FILE \| list \| show ID \| diff LEFT RIGHT]` |
| `spec board` | Create, edit, auto-layout, populate from DAG, or sync collaborative boards | `list\|new\|show\|add\|edit\|connect\|disconnect\|rm\|layout\|populate-dag\|comment\|reply\|resolve\|rename\|history\|context\|export\|import\|push\|pull` |
| `spec review` | Open, judge, block, respond, resolve, approve, or export pinned board reviews | `open\|list\|show\|judge\|block\|respond\|resolve\|comment\|approve\|export\|apply` |
| `spec checkpoint` | List or create annotated `spec/vX.Y.Z` Git checkpoint tags | `list \| approve vX.Y.Z [--commit SHA]` |
| `spec disposition` | Record human review disposition for an affected process | `<process> <reason> [--from REF]` |
| `spec show` / `open` / `edit` | Inspect, launch in GUI/Mermaid editor, or hash-safely edit a registered artifact | `<artifact>`, `--at`, `--open`, `--stdin` |
| `spec config` / `doctor` | Manage layered configuration and diagnose workspace health | `list\|get\|set\|unset [--global]` |
