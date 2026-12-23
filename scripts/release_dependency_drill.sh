#!/usr/bin/env bash
# Only the named ephemeral runner PostgreSQL container; no alternate Docker context/URL.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ $# -eq 2 && "$1" =~ ^ci-(db|stage-[a-z0-9]+-db)$ && "$2" =~ ^[0-9]{4,5}$ ]]
db="$1"; port="$2"
docker_local() { env -u DOCKER_HOST -u DOCKER_CONTEXT docker --context default "$@"; }
request() { curl --noproxy '*' --connect-timeout 1 --max-time 3 -sS "$@" "http://127.0.0.1:$port/$endpoint"; }
wait_ready() {
  for ((attempt=1; attempt<=40; attempt++)); do
    if endpoint=readyz request --fail | grep -q '"status":"ready"'; then return 0; fi
    sleep 1
  done
  return 1
}
wait_unready() {
  for ((attempt=1; attempt<=10; attempt++)); do
    if [[ "$(endpoint=readyz request -o /dev/null -w '%{http_code}')" == 503 ]]; then return 0; fi
    sleep 1
  done
  return 1
}
wait_ready
docker_local stop --timeout 10 "$db" >/dev/null
trap 'docker_local start "$db" >/dev/null 2>&1 || true' EXIT
wait_unready
endpoint=healthz request --fail | grep -q '"status":"alive"'
docker_local start "$db" >/dev/null
wait_ready
trap - EXIT
echo "PostgreSQL interrupted: live=200, ready=503, then recovered to 200."
