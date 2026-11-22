# Metrics Process: Horizon MASE and Anomaly Event F1

## event-f1-and-mase-gate

## Purpose

Score rolling-origin forecasts on `t = 48..119` using Mean Absolute Scaled Error
(`mase`, scaled by warm-up naive lag-1 MAE) and anomaly detection F1 (`anomaly_f1`)
(`event-f1-and-mase-gate`).

## Assumptions

- Naive lag-1 MAE is computed strictly on the warm-up prefix `t = 1..47`.
- An observation at step `t` is flagged as an anomaly when `|z[t]| >= 3.0`.

## Inputs and Outputs

- **Inputs:** Horizon predictions `y_hat[48..119]`, z-scores `z[48..119]`, and
  ground-truth horizon anomaly flags.
- **Outputs:** `mase`, `anomaly_f1`, `false_alarm_rate`, and `horizon_steps`.

## Failure Modes

- Scaling MASE by in-horizon differences instead of warm-up naive error distorts
  cross-regime comparisons.

## Acceptance Checks

- `python3 src/forecast_eval.py --check metrics` verifies `mase <= 0.70`,
  `anomaly_f1 >= 0.85`, and `false_alarm_rate <= 0.05` for the `kalman` candidate.
