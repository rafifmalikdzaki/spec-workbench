# Architecture Process: Single-Step Escalation Cap

## single-step-escalation-cap

## Purpose

Enforce the clinical dose-escalation state machine in
`src/adaptive_dosing/controller.py`: trials start at `D1`, may escalate by at most
`+1` level above the highest tested dose (`d_next <= max_tested + 1`), and may
de-escalate unrestrictedly when EWOC is triggered.

## Assumptions

- Skipping untested intermediate doses is prohibited by DSMB protocol even when
  low doses show zero toxicity.

## Inputs and Outputs

- **Inputs:** Completed cohort history and candidate policy mode
  (`rule-3plus3`, `greedy-utility`, `ewoc-isotonic`).
- **Outputs:** Selected dose level `d_next in {1..6}` for cohort `c`.

## Failure Modes

- Uncapped policies jump directly from `D1` to `D5` on the second cohort.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check architecture`
  verifies that `ewoc-isotonic` never skips an untested dose level across the
  entire 16-cohort trajectory.
