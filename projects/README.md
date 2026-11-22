# Major Multi-Module Reference Projects

Unlike the compact single-script studies in [`examples/`](../examples/README.md), the two reference projects in `projects/` are structured as **multi-module Python packages** (`src/<package>/*.py`) where individual process stages in `design.yaml` own distinct Python modules. Editing a single module triggers granular DVC-style component drift (`code changed (...)` -> `upstream changed (...)`) across only its downstream subgraph.

Both projects can also be materialized as **standalone, multi-commit Git repositories** (`spec/v0.1.0` -> `spec/v0.2.0`) with pre-populated `.spec-workbench/` caches, experiment matrices, execution traces, and approved Lucidchart-style board reviews via [`bootstrap_repos.py`](bootstrap_repos.py).

---

## Project Matrix

| Project | Domain | Multi-Module Package | Key Leakage & Safety Boundary | 3-Run Ablation Matrix (`runs/`) | Trace Diff Pair (`traces/`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **[`fraud-graph-risk-engine/`](fraud-graph-risk-engine/README.md)** | Temporal Bipartite Graph Fraud-Ring & Collusion Detection | `src/fraud_graph/` (`graph_builder.py`, `features.py`, `propagation.py`, `evaluate.py`) | Connected merchant-cluster split (`C0..C3` train vs `C4..C7` eval) + causal edge mask (`t_edge <= t`) + `1/sqrt(1+deg)` retail hub damping | `tabular-0hop` vs `pagerank-2hop` (`diagnostic`) vs `motif-gnn-2hop` (`precision_at_12 = 1.0`, `hub_fp_ratio = 0.0`) | `fraud-pagerank-trace-0001` (`HubFalsePositiveExplosion`) -> `fraud-motif-gnn-trace-0002` |
| **[`clinical-trial-adaptive-dosing/`](clinical-trial-adaptive-dosing/README.md)** | Phase I/II Adaptive Bayesian Dose-Finding & EWOC Controller | `src/adaptive_dosing/` (`cohorts.py`, `posterior.py`, `controller.py`, `evaluate.py`) | Sequential completed-cohort boundary (`1..c-1`) + Pool-Adjacent-Violators (`PAV`) monotone projection + EWOC `0.33` upper credible limit + single-step escalation cap | `3plus3` vs `greedy-utility` (`diagnostic`, `93.75%` overdose) vs `ewoc-isotonic` (`mtd_correct = 1.0` at `D4=80mg`, `overdose_rate = 0.0`) | `dosing-greedy-trace-0001` (`OverdoseExposureViolation`) -> `dosing-ewoc-trace-0002` |

---

## Materializing Standalone Multi-Commit Git Repositories

Run [`bootstrap_repos.py`](bootstrap_repos.py) to create two standalone Git repositories (by default under `../spec-workbench-demos/`):

```bash
PYTHONPATH=src python3 projects/bootstrap_repos.py
```

For each project, `bootstrap_repos.py`:
1. Initializes a standalone Git repository (`git init -b main`), commits the multi-module source package, generates signed evidence snapshots in `reports/evidence/*.json` bound to that commit SHA, locks `design.lock.json`, and tags checkpoint `spec/v0.1.0`.
2. Applies a `v0.2.0` design audit update to `docs/design/modeling.md`, records impact dispositions in `design-review.json` for `modeling`, `metrics`, and `analysis`, refreshes `design.lock.json`, commits, and tags `spec/v0.2.0`.
3. Runs `spec repro` (populating `.spec-workbench/repro.json` and an execution trace), imports both diagnostic/candidate traces from `traces/*.json`, imports the architecture study board from `board/board-export.json`, auto-populates a second Pipeline DAG board (`spec board populate-dag` + `spec board layout`), and opens + judges + approves the pinned design review from `board/review-proposal.json`.

### Inspecting the Standalone Repositories

```bash
# Fraud Graph Risk Engine standalone repo
DEMO_FRAUD=/home/dzakirm/Research/spec-workbench-demos/fraud-graph-risk-engine
uv run spec --root "$DEMO_FRAUD" status --from v0.1.0
uv run spec --root "$DEMO_FRAUD" dag
uv run spec --root "$DEMO_FRAUD" exp show
uv run spec --root "$DEMO_FRAUD" trace diff fraud-pagerank-trace-0001 fraud-motif-gnn-trace-0002
uv run spec --root "$DEMO_FRAUD" board list
uv run spec --root "$DEMO_FRAUD" verify --from v0.1.0 --run-checks

# Clinical Trial Adaptive Dosing standalone repo
DEMO_CLINICAL=/home/dzakirm/Research/spec-workbench-demos/clinical-trial-adaptive-dosing
uv run spec --root "$DEMO_CLINICAL" status --from v0.1.0
uv run spec --root "$DEMO_CLINICAL" dag
uv run spec --root "$DEMO_CLINICAL" exp show
uv run spec --root "$DEMO_CLINICAL" trace diff dosing-greedy-trace-0001 dosing-ewoc-trace-0002
uv run spec --root "$DEMO_CLINICAL" board list
uv run spec --root "$DEMO_CLINICAL" verify --from v0.1.0 --run-checks
```
