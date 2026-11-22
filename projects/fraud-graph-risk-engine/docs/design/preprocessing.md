# Preprocessing Process: Causal Degree-Damped Velocity & Motif Features

## causal-degree-damped-features

## Purpose

Extract causal transaction velocity, shared-device ratio, and 2-hop cyclic motif
counts normalized exclusively by calibration cluster statistics (`C0..C3`).

## Assumptions

- Raw node degree scales super-linearly on legitimate retail hubs; applying
  `1 / sqrt(1 + degree)` damping prevents hub degree from dominating fraud features.

## Inputs and Outputs

- **Inputs:** Causal transaction prefix `t_edge <= t` and frozen calibration
  feature scaler `(mean, std)`.
- **Outputs:** Normalized feature vector `(z_amount, z_velocity, shared_device_score, cyclic_motif_score, merchant_degree)`.

## Failure Modes

- Fitting feature means or standard deviations on held-out clusters `C4..C7`
  violates cluster isolation.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check preprocessing` perturbs all held-out
  `eval_txs` amounts and timestamps by `100x` and asserts that the calibration
  scaler parameters remain bit-identical.
