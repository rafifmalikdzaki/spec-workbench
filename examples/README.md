# Examples

Self-contained reference studies, Markdown design records, Mermaid architecture
diagrams, schema-1 evidence snapshots, collaborative board bundles, and CI/CLI
automation workflows for Spec Workbench.

Every example metric and evidence record in this directory is explicitly tagged
`classification: "synthetic"` (or `"diagnostic"` for intermediate ablations) and
runs deterministically on Python 3.12 standard library modules with zero network
downloads, external databases, or API keys.

---

## Directory overview

| Path | Kind | Highlights |
| --- | --- | --- |
| [grouped-cohort-study/](grouped-cohort-study/README.md) | 7-process clinical study | Clinic-disjoint survival concordance study with `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, stdlib `src/pipeline.py`, JSON + MLflow evidence snapshots, baseline & candidate traces (`trace-baseline.json`, `trace-example.json`), and importable board (`board/board-export.json`) |
| [rag-retrieval-eval/](rag-retrieval-eval/README.md) | 7-process IR benchmark + Board | Lexical BM25 vs Hybrid BM25 + dense RRF (`k = 60`) retrieval benchmark with JSON + W&B evidence snapshots, retrieval span traces (`traces/`), importable board JSON, review proposal, and exported Markdown sign-off (`board/design-review-export.md`) |
| [time-series-anomaly-forecast/](time-series-anomaly-forecast/README.md) | 7-process sensor forecasting + 3-run ablation | Rolling-origin turbine vibration forecasting & anomaly detection demonstrating causal prefix window isolation, a 3-run ablation matrix (`ewma` vs `ar-huber` vs `kalman`), error-to-pass trace diffing, and study board export |
| [agent-tool-routing-bench/](agent-tool-routing-bench/README.md) | 7-process AI agent safety & routing benchmark | Family-disjoint multi-agent tool-routing benchmark comparing unconstrained keyword routing against schema- and policy-constrained rerank routing (`safety_violation_rate == 0.0`), with JSON + W&B evidence, error-to-pass traces, and board review bundle |
| [workflows/](workflows/README.md) | CI & CLI automation | GitHub Actions PR gate (`github-design-verify.yml`), incremental repro & evidence summary action (`github-repro-and-evidence.yml`), three executable local lifecycle scripts (`local-study-lifecycle.sh`, `board-review-lifecycle.sh`, `multi-run-ablation-and-trace-diff.sh`), and agent handoff playbook |
| [study.py](study.py) | Minimal root fixture | Single-file synthetic grouped classification fixture wired into the root repository's own `design.yaml` |

---

## Capability tour across the examples

| Pillar | What to try | Command |
| --- | --- | --- |
| **DVC-style stage repro & 3-run experiment matrix** | Run per-stage checks and compare baseline, diagnostic ablation, and candidate metrics across runs | `uv run spec exp show --sort-by anomaly_f1` |
| **DAG critical path & subgraph slicing** | Slice a 7-stage pipeline to upstream ancestors or downstream dependents | `uv run spec dag modeling --upstream` |
| **LangSmith-style trace rollups & diff** | Inspect metadata-safe span waterfalls, numeric span metrics, and error-to-ok transitions | `uv run spec trace list` / `uv run spec trace diff <left> <right>` |
| **Lucidchart-style board layout & DAG import** | Materialize `design.yaml` processes onto a study board and run topological auto-layout | `uv run spec board populate-dag <board_id>` / `uv run spec board layout <board_id>` |

---

## Quick verification commands

Run all standalone example pipelines and automated workflow scripts from the
repository root:

```sh
python3 examples/grouped-cohort-study/src/pipeline.py --run baseline
python3 examples/grouped-cohort-study/src/pipeline.py --run candidate
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run bm25
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run ewma
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run ar-huber
python3 examples/time-series-anomaly-forecast/src/forecast_eval.py --run kalman
python3 examples/agent-tool-routing-bench/src/eval_agent_router.py --run keyword
python3 examples/agent-tool-routing-bench/src/eval_agent_router.py --run constrained
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
bash examples/workflows/multi-run-ablation-and-trace-diff.sh
```
