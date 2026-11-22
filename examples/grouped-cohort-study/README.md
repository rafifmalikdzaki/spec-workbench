# Example: Grouped Cohort Survival Study

A self-contained, download-free 7-process clinical cohort survival risk study
demonstrating how Spec Workbench links modeling assumptions, leakage guards,
incremental stage checks, multi-run experiment comparisons, and agent traces.

Every metric and evidence snapshot in this study is explicitly labeled
`classification: "synthetic"` and runs on Python 3.12 standard library modules.

---

## Process architecture (`design.yaml`)

| Stage | Design record | Depends on | Decision ID | Stage check (`spec repro`) |
| --- | --- | --- | --- | --- |
| `input` | `docs/design/input.md` | — | `clinic-disjoint-split` | `python3 src/pipeline.py --check input` |
| `preprocessing` | `docs/design/preprocessing.md` | `input` | `train-only-normalization` | `python3 src/pipeline.py --check preprocessing` |
| `loss` | `docs/design/loss.md` | — | `partial-likelihood-l2` | `python3 src/pipeline.py --check loss` |
| `architecture` | `docs/design/architecture.md` | — | `linear-risk-scorer` | `python3 src/pipeline.py --check architecture` |
| `modeling` | `docs/design/modeling.md` | `preprocessing`, `loss`, `architecture` | `deterministic-grid-fit` | `python3 src/pipeline.py --check modeling` |
| `metrics` | `docs/design/metrics.md` | `modeling` | `harrell-c-index-threshold` | `python3 src/pipeline.py --check metrics` |
| `analysis` | `docs/design/analysis.md` | `metrics` | `clinic-stratified-gap` | `python3 src/pipeline.py --check analysis` |

Included Mermaid diagrams (`docs/design/*.mmd`):
- `study-activity.mmd` — End-to-end training and held-out clinic evaluation flow
- `leakage-scenario.mmd` — Contrast between global scaling (leakage) and train-only scaling
- `review-use-cases.mmd` — Reviewer, owner, and verification gate interactions
- `review-sequence.mmd` — Sequence of `spec lock`, `spec repro`, `spec exp`, and `spec verify`

---

## Files included

- `design.yaml` — Process manifest declaring owners, code globs, stage checks, dependency edges, and required evidence.
- `docs/protocol.md` — Research protocol defining the clinic-disjoint split (`clinics 0..7` train, `clinics 8..11` held out) and concordance acceptance bar (`c_index >= 0.75`).
- `src/pipeline.py` — Deterministic synthetic survival risk pipeline supporting `--check <stage>` and `--run baseline|candidate`.
- `runs/` — Raw run output summaries (`baseline-summary.json`, `candidate-summary.json`).
- `reports/evidence/` — Two digest-verified schema-1 evidence snapshots (`json-*.json` baseline and `mlflow-*.json` candidate).
- `trace-example.json` — Metadata-safe schema-1 agent trace (`handoff -> model -> tool -> validation -> result`).
- `design-review.json` — Example pinned design review proposal payload.

---

## Step-by-step walkthrough in an isolated Git repository

Run these commands from the root of the `spec-workbench` checkout to initialize a
scratch Git repository from this study and exercise the full CLI lifecycle:

```sh
TMP=$(mktemp -d)
cp -R examples/grouped-cohort-study/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher

# 1. Lock design manifest and create baseline commit + checkpoint tag
uv run spec --root "$TMP" lock
git -C "$TMP" add .
git -C "$TMP" commit -m "Baseline cohort survival study"
uv run spec --root "$TMP" checkpoint approve v0.1.0

# 2. Inspect inventory, critical-path DAG, and upstream/downstream subgraphs
uv run spec --root "$TMP" inventory
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" dag modeling --upstream
uv run spec --root "$TMP" dag preprocessing --downstream

# 3. Run incremental stage checks (second run skips clean cached stages)
uv run spec --root "$TMP" repro
uv run spec --root "$TMP" repro

# 4. Compare multi-run experiment evidence matrix (DVC-style)
uv run spec --root "$TMP" exp show --sort-by c_index
uv run spec --root "$TMP" exp diff cohort-risk-baseline cohort-risk-candidate

# 5. Ingest and inspect agent trace waterfall (LangSmith-style)
uv run spec --root "$TMP" trace "$TMP/trace-example.json"
uv run spec --root "$TMP" trace list
uv run spec --root "$TMP" trace show cohort-trace-20261122

# 6. Create a study board, populate it from the pipeline DAG, and tidy layout (Lucidchart-style)
BOARD=$(uv run spec --root "$TMP" --json board new "Cohort Architecture" | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
uv run spec --root "$TMP" board populate-dag "$BOARD"
uv run spec --root "$TMP" board layout "$BOARD"
uv run spec --root "$TMP" board show "$BOARD"
```

Launch the interactive web workbench against the scratch repository:

```sh
uv run spec --root "$TMP" serve --port 8790
```
