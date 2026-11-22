# Example: Hybrid RAG Retrieval Evaluation

A complete 7-process information retrieval benchmark comparing lexical BM25
against Hybrid BM25 + dense Reciprocal Rank Fusion (`k = 60`) across
cluster-disjoint query partitions.

All datasets, rankings, and W&B/JSON evidence snapshots in this directory are
explicitly labeled `classification: "synthetic"` and execute with Python 3.12
standard library modules only.

---

## Process architecture (`design.yaml`)

| Stage | Design record | Depends on | Decision ID | Stage check (`spec repro`) |
| --- | --- | --- | --- | --- |
| `input` | `docs/design/input.md` | — | `cluster-disjoint-queries` | `python3 src/eval_retrieval.py --check input` |
| `preprocessing` | `docs/design/preprocessing.md` | `input` | `corpus-only-idf` | `python3 src/eval_retrieval.py --check preprocessing` |
| `loss` | `docs/design/loss.md` | — | `contrastive-margin- floor` | `python3 src/eval_retrieval.py --check loss` |
| `architecture` | `docs/design/architecture.md` | — | `dual-index-retriever` | `python3 src/eval_retrieval.py --check architecture` |
| `modeling` | `docs/design/modeling.md` | `preprocessing`, `loss`, `architecture` | `rrf-k60-fusion` | `python3 src/eval_retrieval.py --check modeling` |
| `metrics` | `docs/design/metrics.md` | `modeling` | `ndcg-at-5-bar` | `python3 src/eval_retrieval.py --check metrics` |
| `analysis` | `docs/design/analysis.md` | `metrics` | `paraphrase-slice-gain` | `python3 src/eval_retrieval.py --check analysis` |

---

## Files included

- `design.yaml` & `docs/protocol.md` — Manifest and retrieval evaluation protocol (`ndcg_at_5 >= 0.80`, zero test-query leakage into IDF statistics).
- `docs/design/*.md` & `docs/design/*.mmd` — Seven Markdown process specifications and four Mermaid diagrams.
- `src/eval_retrieval.py` — Deterministic stdlib evaluator supporting `--run bm25|hybrid` and `--check <stage>`.
- `runs/` — Raw JSON output summaries (`bm25-baseline.json`, `hybrid-rrf.json`).
- `reports/evidence/` — Verified schema-1 JSON baseline (`bm25-lexical-baseline`) and W&B candidate (`hybrid-rrf-k60`) evidence snapshots.
- `board/` — Pre-built collaborative study board export (`board-export.json`), pinned review proposal (`review-proposal.json`), and approved PR sign-off export (`design-review-export.md`).

---

## Step-by-step walkthrough

Run the retrieval evaluator directly:

```sh
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run bm25
python3 examples/rag-retrieval-eval/src/eval_retrieval.py --run hybrid
```

Run the full Git + DVC + Board review lifecycle in a scratch repository:

```sh
TMP=$(mktemp -d)
cp -R examples/rag-retrieval-eval/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher
git -C "$TMP" add .
git -C "$TMP" commit -m "Initial RAG evaluation study"

# 1. Lock manifest and inspect pipeline DAG + critical path
uv run spec --root "$TMP" lock
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" dag modeling --upstream

# 2. Run incremental stage verification checks
uv run spec --root "$TMP" repro

# 3. Compare lexical BM25 vs Hybrid RRF in the experiment comparison matrix
uv run spec --root "$TMP" exp show --sort-by ndcg_at_5
uv run spec --root "$TMP" exp diff bm25-lexical-baseline hybrid-rrf-k60

# 4. Import the study board, run topological auto-layout, and open a pinned design review
IMPORTED=$(uv run spec --root "$TMP" --json board import "$TMP/board/board-export.json" | python3 -c "import sys, json; print(json.load(sys.stdin)['id'])")
uv run spec --root "$TMP" board layout "$IMPORTED"
uv run spec --root "$TMP" review open "$IMPORTED" "$TMP/board/review-proposal.json"
uv run spec --root "$TMP" review list "$IMPORTED"
```
