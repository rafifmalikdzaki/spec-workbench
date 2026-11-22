# Research Protocol: Temporal Bipartite Graph Fraud-Ring & Collusion Detection

## Objective

Detect coordinated account-merchant-device collusion rings in payment transaction
streams using degree-damped temporal graph message passing while preventing
high-volume legitimate merchant hubs from flooding the investigator alert queue.

## Two-Axis Isolation Rule (`merchant-cluster-temporal-split`)

1. **Connected-Cluster Disjointness:** Transactions are partitioned by connected
   merchant-corridor cluster (`clusters C0..C3` calibration vs `clusters C4..C7`
   held-out evaluation). No account, device, or merchant node is shared between
   calibration and evaluation clusters.
2. **Causal Edge Horizon:** When scoring a transaction at timestamp `t`, the
   local subgraph builder may only traverse edges with `t_edge <= t`. Future
   transactions `t_edge > t` are masked out.

## Acceptance Criteria (`topk-precision-and-low-fpr-recall`)

All metrics in this benchmark carry `classification: "synthetic"`:
- Held-out Precision@12 (`precision_at_12`) across evaluation collusion rings must
  be `>= 0.90`.
- Held-out Recall at 2% False Positive Rate (`recall_at_2pct_fpr`) must be `>= 0.85`.
- High-degree merchant hub false-positive ratio (`hub_fp_ratio`) must be `<= 0.05`.
