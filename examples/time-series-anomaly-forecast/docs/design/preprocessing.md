# Preprocessing Process: Causal Prefix Normalization

## causal-prefix-normalization

## Purpose

Compute rolling median and MAD (median absolute deviation) scale factors at each
timestamp `t` using only observations strictly prior to `t`
(`causal-prefix-normalization`).

## Assumptions

- At step `t >= 48`, historical prefix `y[0..t-1]` has positive variance.
- Zero MAD falls back to scale `1.0` so constant sensor plateaus never divide by
  zero.

## Inputs and Outputs

- **Inputs:** Raw observation prefix `y[0..t-1]`.
- **Outputs:** Causal location `mu[t]` and robust scale `sigma[t]` for step `t`.

## Failure Modes

- Computing `mu` or `sigma` over the full array `y[0..119]` leaks future spike
  magnitudes backward into earlier anomaly thresholds.

## Acceptance Checks

- `python3 src/forecast_eval.py --check preprocessing` perturbs future horizon
  observations `y[t..119]` by `+500.0` and asserts that `mu[t]` and `sigma[t]`
  remain bit-identical.
