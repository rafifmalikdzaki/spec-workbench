# Analysis Process: Therapeutic Window Allocation Audit

## therapeutic-window-allocation-audit

## Purpose

Audit patient allocation across sub-therapeutic (`D1..D2`), therapeutic target
(`D3..D4`), and toxic overdose (`D5..D6`) bands, and verify zero consecutive DLT
bursts.

## Assumptions

- Ethical Phase I/II adaptive designs concentrate `>= 70%` of enrolled patients
  in the therapeutic target band (`D3..D4`) while keeping total trial DLTs within
  clinical safety bounds (`total_dlts <= 10`).

## Inputs and Outputs

- **Inputs:** Cohort-by-cohort dose assignments and DLT outcomes.
- **Outputs:** Band allocation percentages and `total_dlts` safety count.

## Failure Modes

- Spending too many cohorts at `D1..D2` deprives patients of therapeutic benefit.

## Acceptance Checks

- `PYTHONPATH=src python3 -m adaptive_dosing.evaluate --check analysis` verifies
  `total_dlts <= 10` and `overdose_rate == 0.0` for `ewoc-isotonic`.
