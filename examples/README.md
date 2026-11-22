# Examples

Self-contained reference studies, Markdown design records, Mermaid architecture
diagrams, schema-1 evidence snapshots, collaborative board bundles, and CI/CLI
automation workflows for Spec Workbench.

Every example metric and evidence record in this directory is explicitly tagged
`classification: "synthetic"` and runs deterministically on Python 3.12 standard
library modules with zero network downloads, external databases, or API keys.

---

## Directory overview

| Path | Kind | Highlights |
| --- | --- | --- |
| [grouped-cohort-study/](grouped-cohort-study/README.md) | 7-process clinical study | Clinic-disjoint survival concordance study with `design.yaml`, `docs/protocol.md`, 7 Markdown specs, 4 Mermaid diagrams, stdlib `src/pipeline.py`, JSON + MLflow evidence snapshots, metadata-safe agent trace (`trace-example.json`), and review brief |
| [rag-retrieval-eval/](rag-retrieval-eval/README.md) | 7-process IR benchmark + Board | Lexical BM25 vs Hybrid BM25 + dense RRF (`k = 60`) retrieval benchmark with JSON + W&B evidence snapshots, importable board JSON (`board/board-export.json`), review proposal, and exported Markdown sign-off (`board/design-review-export.md`) |
| [workflows/](workflows/README.md) | CI & CLI automation | GitHub Actions PR gate (`github-design-verify.yml`), incremental repro & evidence summary action (`github-repro-and-evidence.yml`), executable local study and board review shell scripts, and agent handoff playbook |
| [study.py](study.py) | Minimal root fixture | Single-file synthetic grouped classification fixture wired into the root repository's own `design.yaml` |

---

## Capability tour across the examples

| Pillar | What to try | Command |
| --- | --- | --- |
| **DVC-style stage repro & experiment matrix** | Run per-stage checks and compare baseline vs candidate metrics across runs | `uv run spec exp show --sort-by group_accuracy` |
| **DAG critical path & subgraph slicing** | Slice a 7-stage pipeline to upstream ancestors or downstream dependents | `uv run spec dag modeling --upstream` |
| **LangSmith-style trace rollups & diff** | Inspect metadata-safe span waterfalls, numeric span metrics, and latency deltas | `uv run spec trace list` / `uv run spec trace diff <left> <right>` |
| **Lucidchart-style board layout & DAG import** | Materialize `design.yaml` processes onto a study board and run topological auto-layout | `uv run spec board populate-dag <board_id>` / `uv run spec board layout <board_id>` |

---

## Quick verification commands

Run all four standalone example suites from the repository root:

```sh
python3 examples/grouped-cohort-study/src/pipeline.py --run baseline
python3 examples/grouped-cohort-study/src/pipeline.py --run candidate
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run bm25
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
```
