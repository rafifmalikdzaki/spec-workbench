# Metrics Process: MTD Accuracy & Zero Overdose Gate

## mtd-accuracy-and-zero-overdose-gate

## Purpose

Compute `mtd_correct`, `overdose_rate`, `target_band_rate`, and
`mean_efficacy_rate` across the 16-cohort trial (`48` enrolled patients).

## Assumptions

- True target MTD is `D4 = 80mg`; toxic overdose levels are `D5 = 120mg` and
  `D6 = 160mg`.

## Inputs and Outputs

- **Inputs:** Completed 16-cohort trial trajectory and final MTD recommendation.
- **Outputs:** `mtd_correct`, `overdose_rate`, `target_band_rate`, and
  `total_dlts`.

## Failure Modes

- Evaluating only final MTD accuracy ignores how many in-trial patients were
  exposed to toxic overdose doses during exploration.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check metrics` verifies
  `mtd_correct == 1.0`, `overdose_rate == 0.0`, and `target_band_rate >= 0.70` for
  `ewoc-isotonic`.
