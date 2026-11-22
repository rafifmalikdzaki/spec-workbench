# Example: Grouped Cohort Survival Study

A self-contained, download-free 7-process clinical cohort survival risk study. Every
metric and evidence record is marked `synthetic` and runs using Python 3.12 stdlib
only.

## What is included

- `design.yaml` -- Process manifest declaring owners, code mappings, checks,
  dependency edges, and required synthetic evidence.
- `docs/protocol.md` -- Research protocol defining the clinic-disjoint split and
  concordance acceptance bar.
- `docs/design/*.md` -- Seven Markdown process records (`input`, `preprocessing`,
  `modeling`, `loss`, `architecture`, `metrics`, `analysis`).
- `docs/design/*.mmd` -- Four Mermaid diagrams (`study-activity`, `leakage-scenario`,
  `review-use-cases`, `review-sequence`).
- `src/pipeline.py` -- Runnable synthetic evaluation script with per-stage `--check`
  assertions and `--run baseline|candidate` JSON summaries.
- `runs/` -- Raw run summaries (`baseline-summary.json`, `candidate-summary.json`)
  ready for `spec evidence json`.
- `reports/evidence/` -- Two verified schema-1 content-addressed evidence snapshots
  (`json-*.json` baseline and `mlflow-*.json` candidate).
- `trace-example.json` -- Metadata-only schema-1 agent trace ready for `spec trace`.

## Try it in a scratch Git repo

From the main `spec-workbench` checkout:

```sh
TMP=$(mktemp -d)
cp -R examples/grouped-cohort-study/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher

# Normalize synthetic evidence commit provenance to the scratch commit if running spec verify
uv run spec --root "$TMP" inventory
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" repro
uv run spec --root "$TMP" evidence list
uv run spec --root "$TMP" evidence diff cohort-risk-baseline cohort-risk-candidate
uv run spec --root "$TMP" trace "$TMP/trace-example.json"
```

Run the pipeline directly:

```sh
python3 examples/grouped-cohort-study/src/pipeline.py --run baseline
python3 examples/grouped-cohort-study/src/pipeline.py --run candidate
```
