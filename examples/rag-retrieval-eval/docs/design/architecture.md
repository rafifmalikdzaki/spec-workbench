# Architecture

## architecture-two-stage-index

Keep retrieval, RRF fusion, and evaluation self-contained inside
`src/eval_retrieval.py` using stdlib primitives only so every diff in retrieval
weighting or chunk tokenization can be re-evaluated identically across local CLI
and CI runners.

Check `python3 src/eval_retrieval.py --check architecture` runs end-to-end BM25
and hybrid paths cleanly.
