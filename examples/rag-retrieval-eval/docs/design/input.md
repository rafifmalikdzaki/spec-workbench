# Input

## input-corpus-and-queries

Construct a deterministic 18-document technical handbook corpus spanning 6 topic
clusters (design locks, retrieval fusion, cache keys, vector norms, SQLite WAL,
and webhooks). Pairs of near-paraphrase queries live inside the same cluster so
cluster-disjoint splits (`cluster < 2` dev, `cluster >= 2` held-out) prevent
paraphrase leakage.

Check `python3 src/eval_retrieval.py --check input` verifies dev and held-out
query clusters are disjoint.
