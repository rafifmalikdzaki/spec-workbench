# Preprocessing Process: Completed-Cohort Isotonic PAV Posterior

## completed-cohort-isotonic-pav

## Purpose

Estimate posterior toxicity probabilities and upper 75th-percentile credible
bounds across `D1..D6` from completed cohorts `1..c-1` using Beta-Binomial updates
projected onto the monotone cone via Pool-Adjacent-Violators (`PAV`).

## Assumptions

- Weakly informative prior `Beta(0.5 + 0.15*d, 2.5 - 0.15*d)` encodes baseline
  monotonicity before cohort 1 is observed.

## Inputs and Outputs

- **Inputs:** Completed cohort records `history[0..c-1]`.
- **Outputs:** Monotone posterior mean DLT rates `p_hat[D1..D6]` and upper
  credible quantiles `p_upper75[D1..D6]`.

## Failure Modes

- Small-sample noise without isotonic PAV projection can produce non-monotone
  toxicity reversals (`p_hat[D4] < p_hat[D3]`), causing oscillating dose jumps.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check preprocessing`
  verifies that `p_hat` is strictly non-decreasing across `D1..D6` for any prefix
  of completed cohorts and is invariant to future un-enrolled cohorts.
