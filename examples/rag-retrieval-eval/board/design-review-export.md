# Hybrid BM25 + dense RRF evaluation

- Review 07f27b348774401fac67152e702c0406
- Snapshot 235c93f7916fd2004241856a5d38b50e64b5ee38abf01b95b8f7cd3f6b96b6ef
- Board ca40c6a58e824596828bd22546249828 · revision 6
- Owner alex-author
- Status **approved**

## Objective

Verify cluster-isolated IDF and RRF k=60 fusion before baseline sign-off.

## Verification plan

Confirm nDCG@5 \>= 0.80 with p95 latency delta recorded.

## Selected ideas

- Deterministic chunker · chunker
  > Cluster-disjoint IDF and sliding chunks.
- RRF merger \(k=60\) · fusion
  > Fuse BM25 lexical and dense cosine rankings.

## Checklist

- [x] Clear objective
  - riley-reviewer · pass
- [x] Coherent idea and workflow
  - riley-reviewer · pass
- [x] Named owner
  - riley-reviewer · pass
- [x] Results with evidence or a verification plan
  - riley-reviewer · pass
- [x] Ranker design and IDF fit stay isolated from test queries
  - riley-reviewer · pass

## Discussion

- Blocker b-lat · resolved
  > Verified in hybrid evaluation snapshot.
- Board thread thr-latency · resolved

## Sign-off

- riley-reviewer · verified account · 2026-11-22T04:20:18.547686+00:00
