# Research Protocol: Rolling-Origin Industrial Sensor Anomaly & Drift Forecasting

## Objective

Evaluate causal one-step forecasting and residual anomaly detection on synthetic
multi-regime turbine vibration streams while guaranteeing zero lookahead leakage
from future horizon timestamps into rolling baseline statistics.

## Causal Partition Rule (`rolling-origin-horizon-split`)

1. Warm-up calibration window covers timestamps `t = 0..47`.
2. Rolling evaluation horizon covers timestamps `t = 48..119` across three
   operating regimes (steady load, thermal ramp, and bearing spike).
3. At any evaluation step `t`, preprocessing and state estimation may read only
   historical observations `y[0..t-1]`. Perturbing future values `y[t..119]` must
   leave the state prediction `y_hat[t]` and normalization scale at step `t`
   bit-identical.

## Acceptance Criteria (`event-f1-and-mase-gate`)

All runs in this example are synthetic (`classification: "synthetic"`):
- Mean Absolute Scaled Error (`mase`) on held-out horizon `t = 48..119` must be
  `<= 0.70` for the approved candidate model.
- Anomaly event F1 (`anomaly_f1`) at the `3.0`-sigma residual threshold must be
  `>= 0.85` with false-alarm rate `<= 0.05`.
