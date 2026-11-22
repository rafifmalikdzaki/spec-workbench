# Modeling

## modeling-hybrid-rrf-retriever

Evaluate lexical BM25 (`mode=bm25`) against hybrid BM25 + deterministic semantic
concept vectors combined by Reciprocal Rank Fusion `1 / (k + rank)` with `k=60`
(`mode=hybrid`).

Check `python3 src/eval_retrieval.py --check modeling` verifies hybrid scoring is
deterministic and strictly combines lexical and semantic rankings.
