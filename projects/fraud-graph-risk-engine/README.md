# Major Project 1: Temporal Bipartite Graph Fraud-Ring & Collusion Detection Engine

A multi-module Python package (`src/fraud_graph/`) and full 7-process Spec
Workbench study demonstrating **connected-cluster & causal temporal subgraph
isolation**, **multi-module incremental stage caching** (`spec repro`), a
**3-architecture ablation matrix** (`tabular` vs `pagerank` vs `motif-gnn`),
**LangSmith-style error-to-pass trace diffing**, and **Lucidchart-style board
review**.

All transaction graphs and evidence records in this project are explicitly
tagged `classification: "synthetic"` (or `"diagnostic"`) and run on Python 3.12
standard library modules.

---

## Multi-Module Package Layout (`src/fraud_graph/`)

Because different stages map to distinct Python files in `design.yaml`, editing
`src/fraud_graph/propagation.py` invalidates only `loss`, `architecture`,
`modeling`, `metrics`, and `analysis` while `spec repro` automatically skips
`input` (`graph_builder.py`) and `preprocessing` (`features.py`)!

| Module | Mapped Stages | Responsibility |
| --- | --- | --- |
| `src/fraud_graph/graph_builder.py` | `input` | Disjoint merchant-corridor cluster generator (`C0..C3` train vs `C4..C7` eval) and strictly causal subgraph filter (`t_edge <= t_query`) |
| `src/fraud_graph/features.py` | `preprocessing`, `modeling` | `1/sqrt(1 + degree)` velocity damping, shared-device reciprocity, and Motif-3 cycle counters fitted strictly on `C0..C3` |
| `src/fraud_graph/propagation.py` | `loss`, `architecture`, `modeling` | Focal asymmetric hub loss (`hub_fp_weight = 4.5`) and 3 architectures (`tabular`, `pagerank`, `motif-gnn`) |
| `src/fraud_graph/evaluate.py` | `metrics`, `analysis` | Top-12 investigator precision, Recall@2%FPR, ROC-AUC, and high-degree retail hub false-positive audit |

---

## Three-Architecture Ablation Matrix (`reports/evidence/`)

| Run ID | Class | Architecture | `precision_at_12` (`>= 0.90`) | `recall_at_2pct_fpr` (`>= 0.85`) | `roc_auc` | `hub_fp_ratio` (`<= 0.05`) |
| --- | --- | --- | --- | --- | --- | --- |
| `fraud-tabular-velocity-baseline` | `synthetic` | 0-hop Tabular Amount + Velocity | `0.0000` | `0.0000` | `0.2639` | `0.3750` |
| `fraud-unclipped-pagerank-ablation` | `diagnostic` | Undamped 2-hop PageRank | `0.0000` | `0.0000` | `0.6389` | `0.3750` |
| `fraud-degree-damped-motif-gnn` | `synthetic` | Degree-Damped 2-hop Motif-GNN | `1.0000` | `1.0000` | `1.0000` | `0.0000` |

---

## Standalone Multi-Commit Git Repository

A pre-initialized standalone multi-commit Git repository for this project is
generated at `/home/dzakirm/Research/spec-workbench-demos/fraud-graph-risk-engine`
(or can be regenerated anytime via `python3 projects/bootstrap_repos.py`).

```sh
cd /home/dzakirm/Research/spec-workbench-demos/fraud-graph-risk-engine
uv run --project /home/dzakirm/Research/spec-workbench spec status --from v0.1.0
uv run --project /home/dzakirm/Research/spec-workbench spec dag --format ascii
uv run --project /home/dzakirm/Research/spec-workbench spec repro
uv run --project /home/dzakirm/Research/spec-workbench spec exp show --sort-by precision_at_12
uv run --project /home/dzakirm/Research/spec-workbench spec trace diff fraud-pagerank-trace-0001 fraud-motif-gnn-trace-0002
uv run --project /home/dzakirm/Research/spec-workbench spec board list
uv run --project /home/dzakirm/Research/spec-workbench spec verify --from v0.1.0 --run-checks
```
