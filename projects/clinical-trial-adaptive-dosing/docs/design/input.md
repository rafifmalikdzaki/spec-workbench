# Input Process: Sequential Cohort Response Schedule

## sequential-cohort-boundary

## Purpose

Provide deterministic synthetic toxicity (DLT) and efficacy potential outcomes
across 16 sequential cohorts (`3` patients per cohort, `48` patients total) and
six discrete dose levels `D1..D6`.

## Assumptions

- True DLT probabilities follow a strictly monotone dose-toxicity curve:
  `D1: 0.02, D2: 0.06, D3: 0.14, D4: 0.24 (target MTD), D5: 0.48 (overdose), D6: 0.72 (overdose)`.

## Inputs and Outputs

- **Inputs:** Deterministic patient tolerance thresholds in
  `src/adaptive_dosing/cohorts.py`.
- **Outputs:** Cohort outcome oracle `observe_cohort(cohort_idx, dose_level)` and
  causal history slice `history[:cohort_idx]`.

## Failure Modes

- Conditioning dose selection at cohort `c` on future cohort tolerance thresholds
  `c..16` violates sequential trial causality.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check input` verifies
  monotone dose-toxicity ordering across `D1..D6` and confirms cohort outcomes are
  deterministic and bounded.
