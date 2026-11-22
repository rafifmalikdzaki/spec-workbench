# Analysis Process: High-Degree Merchant Hub False-Positive Bound

## high-degree-hub-fp-bound

## Purpose

Audit false-positive concentration on legitimate high-degree merchant hubs
(`merchant_degree >= 6`) versus low-degree merchants.

## Assumptions

- Undamped graph propagation (`pagerank`) causes legitimate high-volume merchants
  to absorb and re-emit risk from a single isolated bad buyer.

## Inputs and Outputs

- **Inputs:** Held-out alert predictions partitioned by merchant degree.
- **Outputs:** `hub_fp_ratio` (fraction of legitimate hub transactions falsely
  flagged) and `ring_capture_rate`.

## Failure Modes

- A model with `hub_fp_ratio > 0.05` triggers mass merchant-account lockouts in
  production.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check analysis` verifies
  `hub_fp_ratio <= 0.05` and `ring_capture_rate >= 0.90` for `motif-gnn`.
