# Research protocol: Hybrid BM25 + dense RAG retrieval evaluation

## Research question

Does Reciprocal Rank Fusion (`k = 60`) over lexical BM25 and dense cosine
retrieval improve held-out top-5 ranking quality (`ndcg_at_5`) on paraphrase
queries without regressing exact-identifier lookup?

## Experimental unit and split

- **Independent unit:** semantic topic cluster (`cluster_id`).
- **Partitioning:** topic clusters `0..1` tune fusion/stopwords in dev; topic
  clusters `2..5` form the held-out query evaluation set. Paraphrase variants
  never cross the dev/test boundary.
- **Corpus hygiene:** chunks preserve source section headings so identifier
  tokens are never split mid-symbol.

## Baseline, metrics, and acceptance bar

- **Baseline:** lexical BM25 scorer (`bm25-lexical-baseline`).
- **Candidate:** hybrid BM25 + dense unit-vector cosine scorer fused via RRF
  (`hybrid-rrf-k60`).
- **Primary metrics:** `ndcg_at_5`, `recall_at_10`, and `p95_latency_ms` over all
  held-out cluster queries (`held_out_queries`).
- **Synthetic acceptance bar:** `ndcg_at_5 >= 0.80` and zero cluster overlap
  between dev tuning queries and held-out test queries. All numbers carry
  classification `synthetic` and evaluate workflow reproducibility only.
