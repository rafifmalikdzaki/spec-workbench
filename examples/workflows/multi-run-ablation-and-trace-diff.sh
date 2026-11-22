#!/usr/bin/env bash
set -euo pipefail

# End-to-end multi-run experiment ablation matrix (`spec exp`), metadata-safe
# trace comparison (`spec trace diff`), and pipeline-to-board auto-layout
# (`spec board populate-dag` + `spec board layout`).

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SPEC=(uv run --project "$REPO_ROOT" spec)

WORK="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "1) Copying grouped-cohort-study into scratch repository $WORK"
cp -R "$REPO_ROOT/examples/grouped-cohort-study/." "$WORK"
git -C "$WORK" init -b main -q
git -C "$WORK" config user.email "researcher@example.invalid"
git -C "$WORK" config user.name "Researcher"
"${SPEC[@]}" --root "$WORK" lock >/dev/null
git -C "$WORK" add .
git -C "$WORK" commit -m "Baseline cohort survival study" -q
"${SPEC[@]}" --root "$WORK" checkpoint approve v0.1.0 >/dev/null

echo
echo "2) Comparing multi-run experiment matrix sorted by Harrell c-index"
"${SPEC[@]}" --root "$WORK" exp show --sort-by c_index
"${SPEC[@]}" --root "$WORK" exp diff cohort-risk-baseline cohort-risk-candidate

echo
echo "3) Importing baseline and candidate agent traces and diffing span latencies"
"${SPEC[@]}" --root "$WORK" trace "$WORK/trace-baseline.json" >/dev/null
"${SPEC[@]}" --root "$WORK" trace "$WORK/trace-example.json" >/dev/null
"${SPEC[@]}" --root "$WORK" trace list
"${SPEC[@]}" --root "$WORK" trace diff cohort-trace-baseline cohort-trace-20261122

echo
echo "4) Materializing pipeline DAG onto a study board and running topological auto-layout"
BOARD_JSON="$("${SPEC[@]}" --root "$WORK" --json board new "Cohort Pipeline Canvas")"
BOARD_ID="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["id"])' "$BOARD_JSON")"
"${SPEC[@]}" --root "$WORK" board populate-dag "$BOARD_ID" >/dev/null
"${SPEC[@]}" --root "$WORK" board layout "$BOARD_ID"
echo "Multi-run ablation, trace diff, and board auto-layout workflow succeeded."
