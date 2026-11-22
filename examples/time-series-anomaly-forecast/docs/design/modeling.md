# Modeling Process: Robust Kalman Local Trend Filter

## kalman-drift-gain

## Purpose

Track both level and thermal-ramp drift using a Huber-clipped local linear trend
Kalman filter (`kalman-drift-gain`).

## Assumptions

- Thermal ramps introduce piecewise linear drift that a static EWMA lags behind.
- Innovation clipping at `2.5 * sigma[t]` prevents anomaly spikes from corrupting
  the velocity state.

## Inputs and Outputs

- **Inputs:** Causal normalized series and filter gain parameters
  `(alpha_level, beta_trend)`.
- **Outputs:** Horizon predictions `y_hat[48..119]` and residual z-scores
  `z[48..119]`.

## Failure Modes

- Unclipped trend updates after an anomaly spike create an artificial ramp in the
  opposite direction.

## Acceptance Checks

- `python3 src/forecast_eval.py --check modeling` verifies that the `kalman`
  estimator achieves lower forecast error on thermal-ramp segments than `ewma`.
