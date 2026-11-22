# Loss Process: Focal Asymmetric Cost Margin

## focal-asymmetric-cost-margin

## Purpose

Penalize false-positive alerts on high-degree legitimate merchant hubs with an
asymmetric hub-FPR penalty while focusing gradient weight on hard collusion-ring
examples (`gamma = 2.0`).

## Assumptions

- False alerts on high-volume retail merchants freeze thousands of legitimate
  checkouts, carrying 5x higher operational cost than isolated low-degree errors.

## Inputs and Outputs

- **Inputs:** Predicted ring probability `p`, binary label `y`, and merchant
  hub indicator.
- **Outputs:** Non-negative focal asymmetric loss scalar.

## Failure Modes

- Unweighted cross-entropy or unclipped PageRank rewards flagging every
  high-degree merchant hub.

## Acceptance Checks

- `python3 -m fraud_graph.evaluate --check loss` verifies that a false positive on
  a high-degree hub incurs strictly greater loss than an equivalent score on a
  low-degree node.
