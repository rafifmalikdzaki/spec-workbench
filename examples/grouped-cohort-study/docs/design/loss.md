# Loss

## loss-pairwise-concordance

Score ranking quality using a smoothed pairwise concordance objective over all
comparable pairs `(i, j)` within each training clinic where `event_i = 1` and
`time_i < time_j`, with uniform pair weights across clinics.

Equal clinic weighting keeps high-volume sites from dominating the learned
decision weights.

Check `python3 src/pipeline.py --check loss` confirms the pairwise ranking loss
decreases monotonically when moving from uninformative weights to fitted weights
on the training partition.
