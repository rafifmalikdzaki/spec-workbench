# Outputs Directory (`outputs/`)

Unreviewed per-run artifacts, checkpoints, predictions, and scratch logs belong
in this directory and are **ignored by Git** (except for this `README.md`).

## Promoting a run from `outputs/` to `reports/evidence/`

Raw run folders often contain large model weights or row-level predictions that
must not enter version control. To record a reproducible, reviewable evidence
snapshot in Git:

1. Write a compact JSON summary (or log the run to MLflow / Weights & Biases)
   containing aggregate metrics, hyperparameters, and the full 40-character Git
   commit SHA (`provenance.commit`).
2. Import the run into `reports/evidence/` with an explicit evidence class
   (`synthetic`, `diagnostic`, or `measured`):
   ```sh
   uv run spec evidence json outputs/run-001/summary.json --class measured
   ```
3. Compare all recorded snapshots across metrics and parameters:
   ```sh
   uv run spec exp show
   uv run spec exp diff <baseline-id> <candidate-id>
   ```
4. Link the evidence file to its process stage in `design.yaml`:
   ```sh
   uv run spec stage metrics --add-evidence "reports/evidence/json-*.json" --lock
   ```
