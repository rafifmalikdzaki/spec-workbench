#!/usr/bin/env bash
set -euo pipefail

# End-to-end collaborative board and pinned design-review CLI workflow.
# Exercises multi-actor board editing, comment resolution, pinning a snapshot,
# blocker/response/resolution handoffs, checklist judgment, approval, and
# PR-ready Markdown export in an isolated SQLite database.

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SPEC=(uv run --project "$REPO_ROOT" spec)

WORK="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

DB="$WORK/boards.sqlite3"
echo "1) Creating study board and sketching architecture cards"
BOARD_JSON="$("${SPEC[@]}" --json --board-db "$DB" --identity author board new "Feature Leakage Audit")"
BOARD_ID="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["id"])' "$BOARD_JSON")"

"${SPEC[@]}" --board-db "$DB" --identity author board add "$BOARD_ID" "Clinic Split" --kind card --item-id split --x 80 --y 120 >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity author board add "$BOARD_ID" "Scaler Scope" --kind card --item-id scaler --x 360 --y 120 >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity author board edit "$BOARD_ID" scaler --text "Fit imputation and z-score statistics on training clinics only." >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity author board connect "$BOARD_ID" split scaler --label feeds >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity author board layout "$BOARD_ID" >/dev/null

echo "2) Discussing and resolving a canvas thread"
THREAD_JSON="$("${SPEC[@]}" --json --board-db "$DB" --identity reviewer board comment "$BOARD_ID" scaler "Confirm zero-variance fallback handling.")"
THREAD_ID="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["threads"][0]["id"])' "$THREAD_JSON")"
"${SPEC[@]}" --board-db "$DB" --identity author board reply "$BOARD_ID" "$THREAD_ID" "Zero std clamps to 1.0." >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity reviewer board resolve "$BOARD_ID" "$THREAD_ID" >/dev/null

echo "3) Pinning snapshot and opening design review"
REVIEW_JSON="$("${SPEC[@]}" --json --board-db "$DB" --identity author review open "$BOARD_ID" \
  --title "Clinic-disjoint scaling design" \
  --objective "Guarantee normalization statistics fit solely on training clinics." \
  --owner author \
  --results "Verify preprocessing invariance check passes under held-out perturbation." \
  --reviewer reviewer \
  --reviewer peer \
  --item split \
  --item scaler \
  --check "Held-out perturbation leaves scaler unchanged")"
REVIEW_ID="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["id"])' "$REVIEW_JSON")"

echo "4) Running blocker -> response -> resolve -> judge -> approve lifecycle"
BLOCKED_JSON="$("${SPEC[@]}" --json --board-db "$DB" --identity reviewer review block "$REVIEW_ID" custom-1 "Add test asserting null biomarker imputation." --blocker-id blk-null)"
echo "$BLOCKED_JSON" | python3 -c 'import json, sys; assert json.load(sys.stdin)["blockers"][0]["id"] == "blk-null"'
"${SPEC[@]}" --board-db "$DB" --identity author review respond "$REVIEW_ID" blk-null "Added null biomarker imputation check in stage test." >/dev/null
"${SPEC[@]}" --board-db "$DB" --identity peer review resolve "$REVIEW_ID" blk-null "Confirmed check covers null biomarkers." >/dev/null

for CHECK_ID in objective coherence ownership verification custom-1; do
  "${SPEC[@]}" --board-db "$DB" --identity reviewer review judge "$REVIEW_ID" "$CHECK_ID" --pass >/dev/null
done

APPROVED_JSON="$("${SPEC[@]}" --json --board-db "$DB" --identity reviewer review approve "$REVIEW_ID")"
STATUS="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1])["status"])' "$APPROVED_JSON")"
echo "Review status: $STATUS"

echo
echo "5) Exporting PR-ready Markdown record"
"${SPEC[@]}" --board-db "$DB" review export "$REVIEW_ID" --format markdown
