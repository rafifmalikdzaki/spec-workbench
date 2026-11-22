# Architecture Process: Causal State Estimator

## causal-state-estimator

## Purpose

Define the one-step-ahead causal predictor interface supporting three interchangeable
estimators: `ewma` (baseline), `ar-huber` (diagnostic ablation), and `kalman`
(local linear trend candidate) (`causal-state-estimator`).

## Assumptions

- Every estimator updates state `(level, trend)` at step `t` only after emitting
  its one-step prediction `y_hat[t]`.

## Inputs and Outputs

- **Inputs:** Historical prefix `y[0..t-1]` and causal scale `(mu[t], sigma[t])`.
- **Outputs:** Forecast `y_hat[t]` and standardized residual z-score `z[t]`.

## Failure Modes

- Updating filter state with `y[t]` *before* scoring `z[t]` suppresses true
  anomalies by absorbing the spike into the prediction.

## Acceptance Checks

- `python3 src/forecast_eval.py --check architecture` verifies that all three
  registered estimators (`ewma`, `ar-huber`, `kalman`) predict `y_hat[t]` prior to
  observing `y[t]`.
