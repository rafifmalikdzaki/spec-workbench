# Loss Process: Huber Residual Penalty

## huber-residual-penalty

## Purpose

Bound the influence of transient sensor spikes on autoregressive parameter updates
using a Huber loss transition at `delta = 1.5` (`huber-residual-penalty`).

## Assumptions

- Residuals within `[-delta, +delta]` behave quadratically; large spike residuals
  grow linearly so a single outlier cannot destabilize subsequent forecasts.

## Inputs and Outputs

- **Inputs:** Normalized one-step forecast residual `r = (y - y_hat) / sigma` and
  threshold `delta = 1.5`.
- **Outputs:** Scalar Huber loss and clipped innovation gradient.

## Failure Modes

- Unclipped squared error causes a single anomaly spike at `t` to overshoot the
  forecast at `t + 1`, triggering a false-alarm burst.

## Acceptance Checks

- `python3 src/forecast_eval.py --check loss` verifies non-negativity, symmetry,
  and linear gradient saturation beyond `|r| > 1.5`.
