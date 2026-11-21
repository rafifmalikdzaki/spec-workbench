#!/bin/sh
set -eu

checkout=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
scratch=$(mktemp -d)
local_project="spec-local-smoke-$$"
team_project="spec-team-smoke-$$"

local_stack() {
    docker compose -p "$local_project" -f "$checkout/compose.yaml" "$@"
}
team_stack() {
    docker compose -p "$team_project" -f "$checkout/containers/compose.team.yaml" --profile github "$@"
}
cleanup() {
    code=$?
    trap - EXIT
    if [ "$code" -ne 0 ]; then
        local_stack logs --tail=20 >&2 || true
        team_stack logs --tail=20 >&2 || true
    fi
    local_stack down --volumes --remove-orphans >/dev/null 2>&1 || true
    team_stack down --volumes --remove-orphans >/dev/null 2>&1 || true
    rm -rf -- "$scratch"
    exit "$code"
}
wait_for() {
    attempt=0
    until "$@"; do
        attempt=$((attempt + 1))
        [ "$attempt" -lt 20 ] || return 1
        sleep 1
    done
}
set -- $(python3 - <<'PY'
import socket
sockets = [socket.socket() for _ in range(3)]
for sock in sockets:
    sock.bind(("127.0.0.1", 0))
print(*(sock.getsockname()[1] for sock in sockets))
PY
)
export WORKBENCH_PORT="$1" TEAM_HTTP_PORT="$2" TEAM_HTTPS_PORT="$3"
export WORKBENCH_UID="$(id -u)" WORKBENCH_GID="$(id -g)" SPEC_BOARD_ACTOR=local-smoke
export SPEC_WORKSPACE="$scratch/workspace"
export TEAM_BIND=127.0.0.1 BOARD_DOMAIN=localhost BOARD_ORIGIN="https://localhost:$TEAM_HTTPS_PORT"
export BOARD_PROXY_KEY_FILE="$scratch/proxy-key" BOARD_MEMBERS_FILE="$scratch/members.json"
export BOARD_USERS_FILE="$scratch/users" GITHUB_PRIVATE_KEY_FILE="$scratch/github.pem"
export GITHUB_WEBHOOK_KEY_FILE="$scratch/github-webhook-key"
export GITHUB_APP_ID=123 SPEC_GITHUB_REPOSITORIES=example/study
unset MLFLOW_TRACKING_URI MLFLOW_TRACKING_TOKEN MLFLOW_TRACKING_USERNAME
unset MLFLOW_TRACKING_PASSWORD WANDB_API_KEY WANDB_BASE_URL
trap cleanup EXIT
mkdir "$SPEC_WORKSPACE"

local_stack --profile tools build
local_stack up -d workbench
local_url="http://127.0.0.1:$WORKBENCH_PORT"
wait_for curl -fs "$local_url/" > "$scratch/index.html"
grep -q 'Spec Workbench' "$scratch/index.html"
asset=$(sed -n 's/.*src="\(\/assets\/[^"]*\)".*/\1/p' "$scratch/index.html")
[ -n "$asset" ]
curl -fsS "$local_url$asset" -o /dev/null
local_stack exec -T workbench spec board new "Container smoke study" > "$scratch/local-board.json"
board_id=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' < "$scratch/local-board.json")
curl -fsS "$local_url/api/boards/$board_id" | grep -q 'Container smoke study'
local_stack restart workbench
wait_for curl -fs "$local_url/api/boards/$board_id" > /dev/null
local_stack run --rm --no-deps --entrypoint bun tui run typecheck
local_stack run --rm --no-deps trackers spec evidence --help > /dev/null
local_stack run --rm --no-deps --entrypoint python trackers -c     'from mlflow.tracking import MlflowClient; from wandb.apis.public import Run'
echo "Local UI, CLI persistence, TUI and tracker image passed."

openssl rand -hex 32 > "$BOARD_PROXY_KEY_FILE"
openssl rand -hex 32 > "$GITHUB_WEBHOOK_KEY_FILE"
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$GITHUB_PRIVATE_KEY_FILE" 2>/dev/null
printf '%s\n' '{"smoke":"admin"}' > "$BOARD_MEMBERS_FILE"
hash=$(docker run --rm caddy:2.10-alpine caddy hash-password --plaintext 'synthetic-smoke-password')
printf 'smoke %s\n' "$hash" > "$BOARD_USERS_FILE"
chmod 0444 "$BOARD_PROXY_KEY_FILE" "$BOARD_MEMBERS_FILE" "$BOARD_USERS_FILE"     "$GITHUB_PRIVATE_KEY_FILE" "$GITHUB_WEBHOOK_KEY_FILE"

team_stack up -d --build
get_ca() {
    team_stack exec -T proxy cat /data/caddy/pki/authorities/local/root.crt > "$scratch/ca" 2>/dev/null
}
wait_for get_ca
tls() { curl --cacert "$scratch/ca" "$@"; }
https_ready() { [ "$(tls -s -o /dev/null -w '%{http_code}' "$BOARD_ORIGIN/api/session")" = 401 ]; }
wait_for https_ready
wait_for tls -fs -u 'smoke:synthetic-smoke-password' "$BOARD_ORIGIN/api/session" > "$scratch/session"
token=$(python3 - "$scratch/session" <<'PY'
import json
import sys
from pathlib import Path
session = json.loads(Path(sys.argv[1]).read_bytes())
assert session["actor"] == {"id": "smoke", "role": "admin", "verified": True}, session
assert session["board_mode"] == "shared"
print(session["token"])
PY
)
tls -fsS -u 'smoke:synthetic-smoke-password' -H "Origin: $BOARD_ORIGIN"     -H "X-Workbench-Token: $token" -H 'Content-Type: application/json'     -d '{"title":"Shared smoke study"}' "$BOARD_ORIGIN/api/boards" > /dev/null
team_stack restart board
wait_for tls -fs -u 'smoke:synthetic-smoke-password' "$BOARD_ORIGIN/api/boards" > "$scratch/team-boards"
grep -q 'Shared smoke study' "$scratch/team-boards"

signature=$(python3 - "$GITHUB_WEBHOOK_KEY_FILE" <<'PY'
import hashlib
import hmac
import sys
from pathlib import Path
print(hmac.new(Path(sys.argv[1]).read_bytes().strip(), b"{}", hashlib.sha256).hexdigest())
PY
)
[ "$(tls -sS -o /dev/null -w '%{http_code}' -H "X-Hub-Signature-256: sha256=$signature"     -H 'X-GitHub-Event: ping' -d '{}' "$BOARD_ORIGIN/github/webhook")" = 204 ]
echo "Team HTTPS, role, persistence and signed GitHub webhook passed."
