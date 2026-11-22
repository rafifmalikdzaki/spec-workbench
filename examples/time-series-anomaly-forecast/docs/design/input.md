# Input Process: Multi-Regime Turbine Sensor Stream

## rolling-origin-horizon-split

## Purpose

Generate deterministic synthetic vibration telemetry with a warm-up calibration
prefix (`t = 0..47`) and a rolling evaluation horizon (`t = 48..119`) containing
annotated spike anomalies (`rolling-origin-horizon-split`).

## Assumptions

- Timestamps are strictly monotonic (`t = 0..119`) with no duplicate indices.
- Anomaly labels are used solely by `metrics` and `analysis`, never passed to
  `preprocessing` or `modeling`.

## Inputs and Outputs

- **Inputs:** Deterministic synthetic generator seed and regime schedule.
- **Outputs:** Ordered sequence of `(t, y, is_anomaly, regime)` observations split
  into warm-up (`0..47`) and rolling horizon (`48..119`).

## Failure Modes

- Non-monotonic timestamps or missing steps corrupt autoregressive lags.
- Exposing `is_anomaly` ground truth to the forecasting loop leaks target labels.

## Acceptance Checks

- `python3 src/forecast_eval.py --check input` verifies monotonic timestamps,
  disjoint warm-up (`0..47`) and horizon (`48..119`) indices, and presence of
  annotated anomalies in the evaluation horizon.
