# Input

## input-patient-cohort

Generate a deterministic synthetic multi-clinic cohort of 12 clinics with 4
visits per clinic (48 records total). Each record contains `clinic_id`, `time`,
`event`, and two standardized clinical covariates (`biomarker`, `age_score`).

Because observations within the same clinic share site-level measurement offsets,
splitting individual rows across partitions would inflate apparent concordance.
Every clinic belongs wholly to `train` (`clinic_id < 8`) or `held_out`
(`clinic_id >= 8`).

Check `python3 src/pipeline.py --check input` verifies that training and
held-out clinic sets are disjoint and non-empty.
