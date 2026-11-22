# Example: Hybrid RAG Retrieval Evaluation

A second complete 7-process study demonstrating lexical BM25 vs Hybrid BM25 +
dense Reciprocal Rank Fusion (`k = 60`), W&B-formatted synthetic evidence, and
a ready-to-import collaborative board + pinned design review export bundle.

## What is included

- `design.yaml` -- Process manifest for the 7 IR pipeline stages.
- `docs/protocol.md` -- Research protocol defining cluster-disjoint queries and
  synthetic acceptance thresholds (`ndcg_at_5 >= 0.80`).
- `docs/design/*.md` -- Seven Markdown design records covering corpus splits,
  IDF isolation, RRF fusion, contrastive margin, two-stage index, ranking metrics,
  and lexical vs paraphrase failure modes.
- `docs/design/*.mmd` -- Four Mermaid diagrams (`study-activity`, `leakage-scenario`,
  `review-use-cases`, `review-sequence`).
- `src/eval_retrieval.py` -- Runnable stdlib evaluator (`--run bm25|hybrid` and
  `--check <stage>`).
- `runs/` -- Raw JSON summaries (`bm25-baseline.json`, `hybrid-rrf.json`).
- `reports/evidence/` -- Verified schema-1 JSON baseline (`bm25-lexical-baseline`)
  and W&B candidate (`hybrid-rrf-k60`) evidence snapshots.
- `board/` -- Exported study board (`board-export.json`), pinned design review
  brief (`review-proposal.json`), and PR-ready Markdown export
  (`design-review-export.md`).

## Try it

Run the evaluator and compare the two evidence snapshots:

```sh
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run bm25
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
```

Try the full `spec` CLI + board import flow in a scratch directory:

```sh
TMP=$(mktemp -d)
cp -R examples/rag-retrieval-eval/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher
git -C "$TMP" add .
git -C "$TMP" commit -m "Initial RAG evaluation"

uv run spec --root "$TMP" lock
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" repro
uv run spec --root "$TMP" evidence diff bm25-lexical-baseline hybrid-rrf-k60
IMPORTED=$(uv run spec --root "$TMP" --json board import "$TMP/board/board-export.json" | python3 -c "import sys, json; print(json.load(sys.stdin)['id'])")
uv run spec --root "$TMP" review open "$IMPORTED" "$TMP/board/review-proposal.json"
uv run spec --root "$TMP" review list "$IMPORTED"
```
