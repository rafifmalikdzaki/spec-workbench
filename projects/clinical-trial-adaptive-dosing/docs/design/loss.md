# Loss Process: EWOC Overdose Asymmetric Barrier

## ewoc-overdose-asymmetric-barrier

## Purpose

Penalize dose levels whose posterior upper credible toxicity bound exceeds the
overdose threshold (`p_upper75[d] > 0.33`) with an asymmetric barrier penalty
(`-1e6`) while scoring admissible doses by therapeutic utility
(`efficacy - 1.8 * |p_hat - 0.25|`).

## Assumptions

- Patient safety dominates efficacy exploration: a dose that violates Escalation
  With Overdose Control (`EWOC`) is inadmissible regardless of predicted efficacy.

## Inputs and Outputs

- **Inputs:** Posterior toxicity summary `(p_hat[d], p_upper75[d])` and estimated
  efficacy `eff_hat[d]`.
- **Outputs:** Admissibility flag and penalized utility score per dose level.

## Failure Modes

- Pure greedy utility maximization (`greedy-utility` mode) without the EWOC
  barrier escalates into `D5` (`120mg`) and `D6` (`160mg`), exposing patients to
  `>48%` DLT rates.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check loss` verifies that
  any dose with `p_upper75 > 0.33` receives a negative barrier score below all
  EWOC-admissible doses.
