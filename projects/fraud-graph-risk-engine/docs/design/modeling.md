# Modeling Process: Degree-Damped Ring Scorer

## degree-damped-ring-scorer

## Purpose

Combine causal velocity features, 2-hop degree-damped neighborhood messages, and
shared-device cycle interaction terms into the production `motif-gnn` ring scorer.

## Assumptions

- Collusion rings exhibit both elevated 1-hop device sharing and 2-hop cyclic
  merchant return paths.

## Inputs and Outputs

- **Inputs:** Calibration-fitted scaler and causal subgraph at each evaluation
  transaction.
- **Outputs:** Ranked risk scores across held-out evaluation clusters `C4..C7`.

## Failure Modes

- Omitting the cyclic motif interaction term (`tabular` mode) misses low-amount
  distributed smurfing rings.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check modeling` verifies that `motif-gnn`
  achieves higher `precision_at_12` than `tabular` and lower `hub_fp_ratio` than
  `pagerank`.
