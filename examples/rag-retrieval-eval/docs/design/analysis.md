# Analysis

## analysis-lexical-vs-hybrid

Compare exact-symbol queries against paraphrase queries across held-out
clusters, noting where pure BM25 misses synonymous phrasings and where hybrid
fusion incurs higher synthetic latency (`p95_latency_ms`).

All reported numbers are marked `synthetic` and evaluate the retrieval
comparison workflow only.

Check `python3 src/eval_retrieval.py --check analysis` verifies hybrid RRF meets
or exceeds BM25 on `ndcg_at_5` and `recall_at_10`.
