# Evidence Reports (`reports/evidence/`)

Store reviewed, shareable, digest-verified experiment snapshots under
`reports/evidence/*.json`. Keep raw datasets in `data/`, unreviewed run artifacts
in `outputs/`, and local agent traces in `.spec-workbench/traces/`.

## Evidence schema & classification contract

Every file in `reports/evidence/` is a canonical `schema: 1` JSON envelope written
by `spec evidence` and verified by SHA-256 digest:

| Classification | When to use | Verification rule |
| --- | --- | --- |
| `synthetic` | Deterministic unit fixtures, synthetic cohort simulations, or CI smoke runs | Explicitly badged as `synthetic` in CLI tables, web Evidence cards, and PR exports so synthetic numbers are never mistaken for real measurements |
| `diagnostic` | Ablations, dry runs, or debugging evaluations on partial splits | Badged as `diagnostic`; tracks parameter and metric deltas during iteration |
| `measured` | Full benchmark or study evaluations on held-out partitions from a committed revision | Validated by `spec verify` and `spec-github` to confirm `provenance.commit` is an ancestor of `HEAD` and mapped stage code matches that commit |

## Common CLI commands

```sh
# Import evidence from a JSON summary, MLflow, or Weights & Biases
uv run spec evidence json summary.json --class synthetic
uv run --extra mlflow spec evidence mlflow <run_id> --class measured --metric c_index --parameter l2_penalty
uv run --extra wandb spec evidence wandb <entity/project/run> --class measured --metric ndcg_at_5

# Inspect and compare runs
uv run spec evidence list
uv run spec exp show --sort-by c_index
uv run spec exp diff <baseline-id> <candidate-id>
```
