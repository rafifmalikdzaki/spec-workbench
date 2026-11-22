# Preprocessing

## preprocessing-train-only-scaler

Fit median imputation and feature mean/scale transforms exclusively on the
training partition, then reuse those frozen statistics to transform held-out
clinics at evaluation time.

Computing normalization stats across training and held-out rows would leak
site-level covariate shifts into the risk predictor and invalidate clinic
generalization checks.

Check `python3 src/pipeline.py --check preprocessing` mutates held-out covariates
by `+1000` and asserts that `fit_scaler(train)` returns bit-identical parameters.
