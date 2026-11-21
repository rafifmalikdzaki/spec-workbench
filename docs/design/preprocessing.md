# Preprocessing

## preprocessing-fit-scope

Estimate the centering value from the training partition. Reuse it unchanged at
inference. Estimating it from the whole cohort would use held-out information
before evaluation.

Check that perturbing held-out features cannot change the fitted center.
