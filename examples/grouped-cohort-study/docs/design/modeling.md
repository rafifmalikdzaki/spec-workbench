# Modeling

## modeling-regularized-risk

Compare a single-feature standardized baseline risk score (`mode=baseline`)
against an L2-regularized multi-feature linear risk scorer (`mode=candidate`)
evaluated with fixed seed and deterministic weights derived solely from the
training partition.

No hyperparameter sweep runs over the held-out cohort.

Check `python3 src/pipeline.py --check modeling` verifies deterministic output
across repeated invocations and strict separation between training fit and
held-out scoring.
