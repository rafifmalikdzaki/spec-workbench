# Preprocessing

## preprocessing-deterministic-chunking

Normalize queries to lowercase identifier tokens, retain hyphenated/underscored
symbols, and build IDF statistics strictly from the indexed document corpus (with
zero test-query term expansion).

Computing term statistics over held-out queries would leak query distributions
into BM25 IDF weights.

Check `python3 src/eval_retrieval.py --check preprocessing` confirms index IDF
tables remain invariant under held-out query perturbations.
