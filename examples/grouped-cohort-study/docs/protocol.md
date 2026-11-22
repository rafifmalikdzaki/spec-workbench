# Research protocol: Grouped cohort survival risk study

## Research question

Can a regularized linear survival risk model maintain calibrated pairwise ranking
on held-out patient clinics when preprocessing parameters are fit strictly on
training clinics?

## Experimental unit and split

- **Independent unit:** clinical site (`clinic_id`), not individual visits.
- **Partitioning:** clinics `0..7` belong to training; clinics `8..11` belong to
  the held-out evaluation cohort. No clinic appears in both partitions.
- **Exclusions:** zero-duration sentinel records are filtered deterministically
  before splitting; no external patient data or PHI exists in this fixture.

## Baseline, metrics, and acceptance bar

- **Baseline:** unweighted single-feature standardized risk baseline.
- **Candidate:** L2-regularized two-feature linear risk scorer trained with
  pairwise concordance margin optimization.
- **Primary metric:** held-out concordance index (`c_index`) and mean absolute
  clinic calibration gap (`calibration_gap`), evaluated strictly on held-out
  clinics.
- **Synthetic acceptance bar:** `c_index >= 0.75` and zero leakage between train
  and held-out statistics. All numbers in this example are marked `synthetic` and
  support workflow verification only, never clinical claims.
