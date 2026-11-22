# Research Protocol: Adaptive Bayesian Dose-Finding & EWOC Safety Controller

## Objective

Identify the Maximum Tolerated Dose (`MTD`, target toxicity `theta = 0.25`) across
six discrete dose levels (`D1=10mg, D2=20mg, D3=40mg, D4=80mg, D5=120mg, D6=160mg`)
in a sequential 16-cohort Phase I/II trial while strictly preventing patient
allocation to toxic overdose levels (`D5`, `D6` where true DLT rate `> 0.35`).

## Sequential Causal Boundary (`sequential-cohort-boundary`)

1. Cohorts `c = 1..16` enroll 3 patients per cohort sequentially.
2. When choosing the dose for cohort `c`, the posterior estimator may only read
   outcomes from completed cohorts `1..c-1`.
3. **No Skipping Untested Doses (`single-step-escalation-cap`):** The controller
   may escalate by at most `+1` dose level above the highest previously tested
   dose.

## Acceptance Criteria (`mtd-accuracy-and-zero-overdose-gate`)

All simulations in this project carry `classification: "synthetic"`:
- Recommended MTD matches the true target dose `D4 = 80mg` (`mtd_correct == 1.0`).
- Overdose patient allocation fraction (`overdose_rate`, cohorts assigned to `D5`
  or `D6`) must be `== 0.00`.
- Therapeutic target allocation fraction (`target_band_rate`, patients treated at
  `D3` or `D4`) must be `>= 0.70`.
