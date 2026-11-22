# Architecture Process: Bipartite Motif Message Passing

## bipartite-motif-message-passing

## Purpose

Define the 2-hop bipartite account-device-merchant message passing operator in
`src/fraud_graph/propagation.py`, supporting three scoring architectures:
`tabular` (0-hop velocity baseline), `pagerank` (undamped 2-hop propagation), and
`motif-gnn` (degree-damped 2-hop message passing with cyclic motif gating).

## Assumptions

- Symmetric degree normalization `1 / sqrt(deg(u) * deg(v))` attenuates star-graph
  hub radiation while preserving signal across tight 3-account / 2-device rings.

## Inputs and Outputs

- **Inputs:** Normalized node/edge features and causal bipartite adjacency lists.
- **Outputs:** Calibrated risk score `s in [0, 1]` per transaction.

## Failure Modes

- Undamped sum aggregation (`pagerank` mode) amplifies legitimate merchant hub
  scores proportional to transaction volume.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check architecture` verifies bounded `[0, 1]`
  risk scores across all three registered architectures and confirms degree
  damping attenuates star-hub radiation.
