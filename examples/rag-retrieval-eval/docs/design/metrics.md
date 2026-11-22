# Metrics

## metrics-ndcg-and-recall

Report `ndcg_at_5`, `recall_at_10`, synthetic `p95_latency_ms`, and explicit
denominator `held_out_queries`.

Every held-out evaluation snapshot is stored in `reports/evidence/` and tracked
with `spec evidence diff` when moving from `bm25-lexical-baseline` to
`hybrid-rrf-k60`.

Check `python3 src/eval_retrieval.py --check metrics` verifies boundedness in
`[0, 1]` and `ndcg_at_5 >= 0.80` for hybrid RRF on the synthetic fixture.
