# Metrics

## metrics-use-group-accuracy

Take the majority prediction within each held-out group and compute the
fraction of groups classified correctly. A tie resolves to the smaller label.
Report the denominator. The demo applies no statistical decision threshold to
the model metric. The acceptance threshold applies to the workflow checks.

Verify the metric is bounded and the denominator is the number of held-out groups.
