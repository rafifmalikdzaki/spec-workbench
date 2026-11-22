# Analysis

## analysis-subgroup-calibration

Summarize baseline versus regularized risk ranking across held-out clinics while
explicitly labeling every number as `synthetic`.

Limitations: four held-out synthetic clinics support pipeline regression and
leakage checks only; statistical inference over clinical populations requires a
real cohort study outside this example fixture.

Check `python3 src/pipeline.py --check analysis` confirms the candidate score
improves or matches the baseline on held-out concordance without leakage.
