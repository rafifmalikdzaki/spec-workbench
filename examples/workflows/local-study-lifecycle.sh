#!/usr/bin/env bash
set -euo pipefail

# End-to-end local Git + DVC-style CLI lifecycle using spec-workbench.
# Creates a scratch Git repository, initializes design tracking, approves v0.1.0,
# introduces an implementation change, runs incremental repro, imports synthetic
# evidence, records an impact disposition, and passes `spec verify --run-checks`.

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SPEC=(uv run --project "$REPO_ROOT" spec)

WORK="$(mktemp -d)"
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "1) Creating scratch study repository at $WORK"
git -C "$WORK" init -b main -q
git -C "$WORK" config user.email "researcher@example.invalid"
git -C "$WORK" config user.name "Researcher"

mkdir -p "$WORK/src"
cat <<'PY' > "$WORK/src/study.py"
import json

def run_study():
    return {
        "id": "demo-baseline",
        "classification": "synthetic",
        "status": "finished",
        "metrics": {"accuracy": 0.85, "held_out_groups": 4},
        "parameters": {"fit_partition": "train"},
    }

if __name__ == "__main__":
    print(json.dumps(run_study()))
PY

cat <<'EOF' > "$WORK/pyproject.toml"
[project]
name = "local-lifecycle-demo"
version = "0.1.0"
requires-python = ">=3.12"
EOF

"${SPEC[@]}" --root "$WORK" init --owner lead-owner --backup backup-owner >/dev/null
"${SPEC[@]}" --root "$WORK" stage preprocessing \
  --add-code src/study.py \
  --add-check "python3 src/study.py" \
  --lock >/dev/null

git -C "$WORK" add .
git -C "$WORK" commit -m "Initial study design baseline" -q
"${SPEC[@]}" --root "$WORK" checkpoint approve v0.1.0 >/dev/null

echo
echo "2) Inspecting DAG, upstream subgraph, and running initial incremental repro"
"${SPEC[@]}" --root "$WORK" dag --format ascii
"${SPEC[@]}" --root "$WORK" dag modeling --upstream
"${SPEC[@]}" --root "$WORK" repro

echo
echo "3) Modifying src/study.py and checking diff + status + repro"
cat <<'PY' > "$WORK/src/study.py"
import json

def run_study():
    return {
        "id": "demo-candidate",
        "classification": "synthetic",
        "status": "finished",
        "metrics": {"accuracy": 0.91, "held_out_groups": 4},
        "parameters": {"fit_partition": "train", "regularized": True},
    }

if __name__ == "__main__":
    print(json.dumps(run_study()))
PY

"${SPEC[@]}" --root "$WORK" status --from v0.1.0
"${SPEC[@]}" --root "$WORK" diff --stat --from v0.1.0
"${SPEC[@]}" --root "$WORK" repro --dry-run

echo
echo "4) Committing candidate source, recording synthetic evidence, disposition, and lock"
git -C "$WORK" add src/study.py
git -C "$WORK" commit -m "Improve synthetic candidate model" -q
HEAD_SHA="$(git -C "$WORK" rev-parse HEAD)"

python3 - "$WORK" "$HEAD_SHA" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

work = Path(sys.argv[1])
sha = sys.argv[2]
summary = json.loads(subprocess.check_output(["python3", str(work / "src/study.py")], text=True))
summary["commit"] = sha
summary["config"] = "l2-regularized"
summary["data"] = "synthetic-groups-4"
(work / "run-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
PY

EVIDENCE_JSON="$("${SPEC[@]}" --root "$WORK" --json evidence json "$WORK/run-summary.json" --class synthetic)"
EVIDENCE_PATH="$(python3 -c 'import json, sys; print(json.loads(sys.argv[1]))' "$EVIDENCE_JSON")"
rm -f "$WORK/run-summary.json"

"${SPEC[@]}" --root "$WORK" stage metrics --add-evidence "$EVIDENCE_PATH" >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 preprocessing \
  "Verified train-only preprocessing preserved under candidate scoring." >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 modeling \
  "Downstream impact expected from preprocessing change." >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 loss \
  "Loss formulation unchanged under preprocessing update." >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 architecture \
  "Single-script architecture unchanged." >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 metrics \
  "Pinned new synthetic candidate evidence." >/dev/null
"${SPEC[@]}" --root "$WORK" disposition --from v0.1.0 analysis \
  "Confirmed metrics threshold holds on synthetic fixture." >/dev/null
"${SPEC[@]}" --root "$WORK" lock >/dev/null

git -C "$WORK" add design.yaml design.lock.json design-review.json reports/
git -C "$WORK" commit -m "Lock design and attach synthetic candidate evidence" -q

echo
echo "5) Inspecting experiment matrix, trace summary, and running final verification gate"
"${SPEC[@]}" --root "$WORK" exp show --sort-by accuracy
"${SPEC[@]}" --root "$WORK" trace list
"${SPEC[@]}" --root "$WORK" verify --from v0.1.0 --run-checks
echo "Local study lifecycle completed successfully."
