# Metrics Process: Top-K Investigator Precision & Low-FPR Recall

## topk-precision-and-low-fpr-recall

## Purpose

Evaluate held-out transaction rankings on clusters `C4..C7` using
`precision_at_12`, `recall_at_2pct_fpr`, and `roc_auc`.

## Assumptions

- Fraud operations teams inspect a fixed daily budget of top-ranked alerts
  (`K = 12` in the synthetic benchmark slice) and require a strict 2% FPR ceiling.

## Inputs and Outputs

- **Inputs:** Held-out transaction risk scores and ground-truth collusion labels.
- **Outputs:** `precision_at_12`, `recall_at_2pct_fpr`, `roc_auc`, and
  `hub_fp_ratio`.

## Failure Modes

- Evaluating accuracy at a 0.5 threshold ignores extreme class imbalance and
  alert-queue capacity limits.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check metrics` verifies
  `precision_at_12 >= 0.90` and `recall_at_2pct_fpr >= 0.85` for `motif-gnn`.
