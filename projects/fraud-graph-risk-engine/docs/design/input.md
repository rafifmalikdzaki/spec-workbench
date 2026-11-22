# Input Process: Connected-Cluster & Causal Edge Partitioning

## merchant-cluster-temporal-split

## Purpose

Construct deterministic synthetic payment transactions across eight merchant
corridor clusters (`C0..C7`), separating calibration clusters (`C0..C3`) from
held-out evaluation clusters (`C4..C7`) and enforcing causal edge masking
(`t_edge <= t_query`).

## Assumptions

- Fraud rings form dense cyclic motifs (3-cycles of accounts sharing devices and
  rapid cash-out merchants), whereas legitimate merchant hubs have high in-degree
  with star topology and low device-sharing reciprocity.

## Inputs and Outputs

- **Inputs:** Deterministic cluster topology specification in
  `src/fraud_graph/graph_builder.py`.
- **Outputs:** Disjoint `(train_txs, eval_txs)` transaction lists and causal
  adjacency builder `causal_subgraph(txs, max_time)`.

## Failure Modes

- Edge-random train/test splitting places transactions from the same mule account
  into both splits, leaking node labels.
- Including edges with `t_edge > t_query` leaks future chargeback bursts backward.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check input` verifies zero node overlap
  between calibration and evaluation clusters and confirms `causal_subgraph`
  excludes all edges with `t_edge > max_time`.
