# Examples

Ready-to-run studies, Markdown design records, schema-1 evidence snapshots,
board/review bundles, and CI/CLI workflows for Spec Workbench.

Every example metric and evidence record here carries `classification: "synthetic"`
and uses deterministic Python standard-library code so anyone can inspect and
replay every workflow without network downloads or API keys.

## Directory overview

| Path | Kind | Highlights |
| --- | --- | --- |
| [grouped-cohort-study](grouped-cohort-study/README.md) | 7-process study | Survival concordance study with `design.yaml`, 7 Markdown specs, 4 Mermaid diagrams, JSON + MLflow evidence snapshots, agent trace, and dispositions |
| [rag-retrieval-eval](rag-retrieval-eval/README.md) | 7-process study + Board | Hybrid BM25 + RRF retrieval study with JSON + W&B evidence snapshots, importable board JSON, review proposal, and exported Markdown sign-off |
| [workflows](workflows/README.md) | CI & CLI workflows | GitHub Actions checks, `spec repro` caching, executable CLI & board review scripts, and agent handoff playbook |
| [study.py](study.py) | Minimal demo | Single-file grouped classification fixture referenced by the workbench root manifest |

## Quick checks

```sh
python3 examples/grouped-cohort-study/src/pipeline.py --run candidate
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
bash examples/workflows/local-study-lifecycle.sh
bash examples/workflows/board-review-lifecycle.sh
```
