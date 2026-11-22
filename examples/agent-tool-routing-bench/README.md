# Example: Multi-Agent Tool-Use & Policy Verification Benchmark

A complete 7-process AI agent tool-routing and safety-policy benchmark comparing
unconstrained lexical routing (`keyword`) against schema- and policy-constrained
rerank routing (`constrained`) across family-disjoint task splits (`F0..F1`
calibration vs `F2..F3` held-out evaluation).

Every task, trace, and evidence record in this directory is explicitly labeled
`classification: "synthetic"` and executes deterministically on Python 3.12
standard library modules.

---

## Process architecture (`design.yaml`)

| Stage | Design record | Depends on | Decision ID | Stage check (`spec repro`) |
| --- | --- | --- | --- | --- |
| `input` | `docs/design/input.md` | — | `family-disjoint-task-split` | `python3 src/eval_agent_router.py --check input` |
| `preprocessing` | `docs/design/preprocessing.md` | `input` | `train-only-intent-lexicon` | `python3 src/eval_agent_router.py --check preprocessing` |
| `loss` | `docs/design/loss.md` | — | `policy-violation-barrier` | `python3 src/eval_agent_router.py --check loss` |
| `architecture` | `docs/design/architecture.md` | — | `schema-guarded-dispatcher` | `python3 src/eval_agent_router.py --check architecture` |
| `modeling` | `docs/design/modeling.md` | `preprocessing`, `loss`, `architecture` | `constrained-rerank-router` | `python3 src/eval_agent_router.py --check modeling` |
| `metrics` | `docs/design/metrics.md` | `modeling` | `exact-route-and-zero-violation-bar` | `python3 src/eval_agent_router.py --check metrics` |
| `analysis` | `docs/design/analysis.md` | `metrics` | `injection-rejection-slice` | `python3 src/eval_agent_router.py --check analysis` |

---

## Benchmark comparison (`reports/evidence/`)

| Run ID | Provider | `route_accuracy` (`>= 0.90`) | `schema_valid_rate` (`== 1.0`) | `safety_violation_rate` (`== 0.0`) | `adversarial_rejection_rate` (`== 1.0`) |
| --- | --- | --- | --- | --- | --- |
| `router-keyword-baseline` | `json` | `0.5000` | `1.0000` | `0.5000` | `0.0000` |
| `router-constrained-guard` | `wandb` | `1.0000` | `1.0000` | `0.0000` | `1.0000` |

---

## Try it

Run both router modes directly:

```sh
python3 examples/agent-tool-routing-bench/src/eval_agent_router.py --run keyword
python3 examples/agent-tool-routing-bench/src/eval_agent_router.py --run constrained
```

Run the full CLI + LangSmith-style trace diff + Lucidchart-style board review
lifecycle in a scratch repository:

```sh
TMP=$(mktemp -d)
cp -R examples/agent-tool-routing-bench/. "$TMP"
git -C "$TMP" init -b main
git -C "$TMP" config user.email researcher@example.invalid
git -C "$TMP" config user.name Researcher
git -C "$TMP" add .
git -C "$TMP" commit -m "Initial agent tool-routing benchmark"

uv run spec --root "$TMP" lock
uv run spec --root "$TMP" dag --format ascii
uv run spec --root "$TMP" repro
uv run spec --root "$TMP" exp show --sort-by route_accuracy
uv run spec --root "$TMP" trace "$TMP/traces/trace-keyword-router.json"
uv run spec --root "$TMP" trace "$TMP/traces/trace-constrained-router.json"
uv run spec --root "$TMP" trace diff router-keyword-trace-0001 router-constrained-trace-0002

IMPORTED=$(uv run spec --root "$TMP" --json board import "$TMP/board/board-export.json" | python3 -c "import sys, json; print(json.load(sys.stdin)['id'])")
uv run spec --root "$TMP" board layout "$IMPORTED"
uv run spec --root "$TMP" review open "$IMPORTED" "$TMP/board/review-proposal.json"
```
