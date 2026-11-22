# Modeling Process: EWOC Isotonic Utility Policy

## ewoc-isotonic-utility-policy

## Purpose

Combine the isotonic PAV toxicity posterior, EWOC safety barrier, and single-step
escalation cap to guide all 16 cohorts and select the final recommended MTD.

## Assumptions

- Once lower doses (`D1..D3`) show low posterior toxicity, the controller steps
  monotonically to `D4 = 80mg` (`p_true = 0.24`) and halts before `D5` (`120mg`)
  when `p_upper75[D5]` crosses the EWOC ceiling.

## Inputs and Outputs

- **Inputs:** Sequential cohort oracle and policy configuration.
- **Outputs:** Full 16-cohort dose trajectory, DLT counts, efficacy responses, and
  final recommended MTD.

## Failure Modes

- Classical `3+3` stops early at `D3` after a single stochastic DLT, under-dosing
  later cohorts; `greedy-utility` escalates into `D5`/`D6` overdose levels.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check modeling` verifies
  that `ewoc-isotonic` achieves higher `target_band_rate` than `rule-3plus3` and
  lower `overdose_rate` than `greedy-utility`.
