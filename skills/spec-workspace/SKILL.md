---
name: spec-workspace
description: Operate a Spec Workbench workspace end-to-end across all four pillars — Git/DVC pipeline manifests & incremental stage repro (spec stage, spec lock, spec repro, spec exp), DAG critical-path inspection & Mermaid display auto-opening (spec dag, spec open), LangSmith-style metadata-safe trace observability & diffing (spec trace list/show/diff), and Lucidchart-style collaborative boards & pinned design reviews (spec board populate-dag/layout/edit/push/pull, spec review).
---

# Spec Workspace Skill

Use this skill whenever you are initializing, editing, verifying, comparing, or
reviewing a study repository managed by **Spec Workbench** (`design.yaml` +
`design.lock.json` + `.spec-workbench/boards.sqlite3`).

For source-level PR impact analysis and line-cited agent findings, see also
[research-design](../research-design/SKILL.md). For formal TLA+ state-machine
verification of board or review store changes, see
[verify-boards](../verify-boards/SKILL.md) and
[verify-board-reviews](../verify-board-reviews/SKILL.md).

---

## 1. Diagnose and Configure the Workspace

Always place global flags (`--root`, `--server`, `--identity`, `--board-db`)
**before** the `spec` subcommand, and output flags (`--json`, `--human`,
`--no-color`) anywhere:

```sh
uv run spec doctor                                  # verify git, manifest, lock, board DB, display, Mermaid editor
uv run spec config list                             # inspect active repo and global settings
uv run spec config set base v0.1.0                  # pin default comparison baseline
uv run spec config set --global mermaid_editor code # pin preferred GUI Mermaid editor
```

When `--from` is omitted, comparison commands (`status`, `diff`, `dag`, `verify`,
`disposition`, `context`, `agent-start`) resolve the baseline automatically:
`--from` flag -> `SPEC_BASE` env -> `spec config` `base` -> latest `spec/v*` tag -> `HEAD`.

---

## 2. Pillar 1 — DVC-Style Pipeline Manifest, Incremental Repro & Experiment Matrix

1. **Scaffold or update a process stage (`spec init`, `spec stage`):**
   ```sh
   uv run spec init --owner <lead> --backup <peer>
   uv run spec stage preprocessing \
     --add-code src/pipeline.py \
     --add-check "python3 src/pipeline.py --check preprocessing" \
     --add-dep input \
     --lock
   ```
2. **Run content-addressed incremental stage checks (`spec repro`):**
   ```sh
   uv run spec repro --dry-run                 # preview [WOULD RUN] vs [WOULD SKIP] and exact drift reasons
   uv run spec repro                           # execute stale stages in topological order
   uv run spec repro modeling --single-item    # execute one stage only
   uv run spec repro preprocessing --downstream # execute stage and all downstream dependents
   ```
   `spec repro` caches component hashes (`doc`, `diagrams`, `files`, `upstream`)
   in `.spec-workbench/repro.json` and reports exact drift causes (`doc changed`,
   `diagrams changed`, `code changed (...)`, `upstream changed (...)`).
3. **Import and compare multi-run evidence (`spec evidence`, `spec exp`):**
   Every evidence snapshot in `reports/evidence/` requires an explicit
   classification (`synthetic`, `diagnostic`, or `measured`):
   ```sh
   uv run spec evidence json runs/candidate.json --class synthetic
   uv run spec exp show --sort-by c_index
   uv run spec exp diff <baseline-id> <candidate-id>
   ```
4. **Enforce the pre-commit / PR verification gate (`spec verify`):**
   ```sh
   uv run spec verify --run-checks
   ```

See [CLI reference](references/cli-reference.md) for exit codes (`0`, `1`, `2`)
and all subcommand flags.

---

## 3. Pillar 2 — DAG Topology, Critical Path & Mermaid Display Opener

Inspect the process dependency graph, critical path (weighted by `repro.json`
stage durations when available, or hop count otherwise), and upstream/downstream
cones:

```sh
uv run spec dag --format ascii                          # layered rows + affected/review/repro tags + critical path
uv run spec dag modeling --upstream                     # upstream ancestors of modeling
uv run spec dag preprocessing --downstream              # downstream dependents of preprocessing
uv run spec dag --only-affected                         # slice DAG to affected processes only
uv run spec dag --format mermaid --open                 # write preview & auto-open in GUI Mermaid editor if display available
uv run spec dag --export                                # atomically export docs/design/pipeline.mmd
```

---

## 4. Pillar 3 — LangSmith-Style Metadata-Safe Traces & Diffing

Spec Workbench traces record hierarchical execution spans (`handoff`, `model`,
`tool`, `validation`, `retry`, `result`) with finite numeric `metrics` and
label-validated `attributes` while strictly blocking raw prompts, chain of
thought, and PII:

```sh
uv run spec agent-start --json                          # start agent handoff trace bound to current impact digest
uv run spec trace path/to/trace.json                    # validate and store a schema-1 trace
uv run spec trace list                                  # list traces with span counts, total duration, and metrics
uv run spec trace show <trace-id>                       # inspect span tree and per-span metrics/attributes
uv run spec trace diff <baseline-trace> <candidate-trace> # compare total duration, metric deltas, and span status changes
```

See [Evidence and trace schemas](references/evidence-and-traces.md) for exact JSON
contracts and Python `Trace` context-manager usage.

---

## 5. Pillar 4 — Lucidchart-Style Collaborative Boards & Pinned Reviews

1. **Create a study board, import the pipeline DAG, and auto-layout (`Tidy`):**
   ```sh
   BOARD=$(uv run spec --json board new "Study Canvas" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
   uv run spec board populate-dag "$BOARD"              # materialize design.yaml stages & depends_on wires
   uv run spec board layout "$BOARD"                    # deterministic topological rank layout
   ```
2. **Edit items, connect wires, and manage discussion threads:**
   ```sh
   uv run spec board add "$BOARD" "Hypothesis" --kind note --item-id hyp-1
   uv run spec board edit "$BOARD" hyp-1 --text "Check subgroup calibration."
   uv run spec board connect "$BOARD" hyp-1 metrics --label tests
   uv run spec board comment "$BOARD" hyp-1 "Verify held-out sample size."
   ```
3. **Pin an immutable snapshot and run multi-reviewer sign-off (`spec review`):**
   ```sh
   uv run spec review open "$BOARD" \
     --title "Calibration review" \
     --objective "Verify train-only scaling." \
     --owner alex-lead \
     --results "Perturbation check passes." \
     --reviewer sam-reviewer \
     --item preprocessing \
     --item metrics \
     --check "Held-out perturbation leaves scaler unchanged"
   uv run spec --identity sam-reviewer review judge <review-id> objective --pass
   uv run spec --identity sam-reviewer review approve <review-id>
   uv run spec review export <review-id> --format markdown > design-review.md
   ```

See [Boards and reviews guide](references/boards-and-reviews.md) for per-field
CAS conflict resolution, remote board `push`/`pull`, and review blocker handoffs.
