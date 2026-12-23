#!/usr/bin/env bash
# Actual release rehearsal, only inside a disposable GitHub-hosted runner.
set -euo pipefail
[[ $# -eq 3 && ( "$1" == --plan || "$1" == --apply ) ]] || {
  echo 'Usage: scripts/staging_release.sh (--plan|--apply) <main baseline sha> <main candidate sha>' >&2; exit 2; }
mode="$1"; baseline_sha="$2"; candidate_sha="$3"
[[ "$baseline_sha" =~ ^[a-f0-9]{40}$ && "$candidate_sha" =~ ^[a-f0-9]{40}$ && "$baseline_sha" != "$candidate_sha" ]] ||
  { echo 'Expected two distinct full commit SHAs.' >&2; exit 2; }
[[ "$(git rev-parse HEAD)" == "$candidate_sha" ]]
git merge-base --is-ancestor "$baseline_sha" "$candidate_sha"
if [[ "$mode" == --plan ]]; then
  echo "Baseline $baseline_sha -> candidate $candidate_sha -> forced failure -> restore baseline"
  exit 0
fi
repository="${GITHUB_REPOSITORY:-}"
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted &&
   "${GITHUB_REF:-}" == refs/heads/main && "${GITHUB_EVENT_NAME:-}" == workflow_dispatch &&
   "${repository,,}" == puaa-team/group2 ]]
d() { env -u DOCKER_HOST -u DOCKER_CONTEXT docker --context default "$@"; }
repo=ghcr.io/puaa-team/group2-control
prefix="ci-stage-${GITHUB_RUN_ID}${GITHUB_RUN_ATTEMPT}"
db="$prefix-db"; api="$prefix-api"; network="$prefix-net"; volume="$prefix-runtime"
out=test-results/staging
mkdir -p "$out"
tmp="$(mktemp -d)"
chmod 700 "$tmp"
save="$tmp/pre-release.dump"
backup_ready=0; phase="setup"
export POSTGRES_PASSWORD="$(openssl rand -hex 32)"
export MT_DATABASE_PASSWORD="$POSTGRES_PASSWORD"
admin_password="$(openssl rand -hex 24)"
export MT_ALLOWED_ORIGINS='http://127.0.0.1'
report() { printf '%s\n' "$*" | tee -a "$out/summary.md"; }
port() {
  local value
  value="$(d port "$api" 8000/tcp)"
  [[ "$value" =~ ^127\.0\.0\.1:([0-9]{4,5})$ ]]
  printf '%s\n' "${BASH_REMATCH[1]}"
}
status() { curl --noproxy '*' -sS --connect-timeout 1 --max-time 3 "$@" "http://127.0.0.1:$(port)/$endpoint"; }
wait_ready() {
  for ((attempt=1; attempt<=45; attempt++)); do
    if endpoint=readyz status --fail 2>/dev/null | grep -q '"status":"ready"'; then
      endpoint='' status --fail | grep -q 'assets/index-' && return 0
    fi
    sleep 1
  done
  return 1
}
probe() { printf '%s\n' "$admin_password" | python3 scripts/staging_release_probe.py "$(port)" "$1"; }
stop_api() { d rm -f "$api" >/dev/null 2>&1 || true; }
runtime=()
run_cli() { d run --rm -i "${runtime[@]}" "$1" "${@:2}"; }
start_api() {
  stop_api
  d run -d --name "$api" -p '127.0.0.1::8000' "${runtime[@]}" "$1" serve >/dev/null
  [[ "$(d inspect --format '{{.Image}}' "$api")" == "$(d image inspect --format '{{.Id}}' "$1")" ]]
}
rollback() {
  ((backup_ready == 1)) || return 1
  stop_api
  d start "$db" >/dev/null || return 1
  for ((attempt=1; attempt<=30; attempt++)); do
    if d exec "$db" pg_isready -h 127.0.0.1 -U model_platform -d model_platform >/dev/null 2>&1; then break; fi
    sleep 1
  done
  # Recreate the disposable DB so tables added by candidate cannot survive the rollback.
  d exec "$db" dropdb -U model_platform --if-exists --force model_platform &&
    d exec "$db" createdb -U model_platform model_platform &&
    d exec -i "$db" pg_restore -U model_platform -d model_platform --exit-on-error <"$save" &&
    start_api "$baseline" && wait_ready && probe read
}
cleanup() {
  local exit_code="$?"
  trap - EXIT
  if ((exit_code != 0)); then
    report "Rehearsal failed during $phase."
    if ((backup_ready == 1)); then
      if rollback; then report 'Baseline and database restored after failure.'; else report 'Automatic fallback check also failed.'; fi
    fi
  fi
  stop_api
  d rm -f "$db" >/dev/null 2>&1 || true
  d network rm "$network" >/dev/null 2>&1 || true
  d volume rm "$volume" >/dev/null 2>&1 || true
  rm -rf -- "$tmp"
  exit "$exit_code"
}
trap cleanup EXIT
resolve() {
  local reference="$repo:$1" digest
  d pull --platform linux/amd64 "$reference" >&2
  digest="$(d image inspect --format '{{ range .RepoDigests }}{{println .}}{{ end }}' "$reference" | grep -E '^ghcr\.io/puaa-team/group2-control@sha256:[0-9a-f]{64}$' | head -1)"
  [[ -n "$digest" ]]
  printf '%s\n' "$digest"
}
baseline="$(resolve "$baseline_sha")"
candidate="$(resolve "$candidate_sha")"
report "Baseline commit: $baseline_sha; pinned: $baseline"
report "Candidate commit: $candidate_sha; pinned: $candidate"
d network create "$network" >/dev/null
d volume create "$volume" >/dev/null
d run --rm --network none --user 0 -v "$volume:/runtime" --entrypoint python "$baseline"   -c 'import os; os.chown("/runtime",10001,10001)'
d run -d --name "$db" --network "$network" -e POSTGRES_PASSWORD --memory 768m   -e POSTGRES_USER=model_platform -e POSTGRES_DB=model_platform postgres:17-bookworm >/dev/null
for ((attempt=1; attempt<=40; attempt++)); do
  if d exec "$db" pg_isready -h 127.0.0.1 -U model_platform -d model_platform >/dev/null 2>&1; then break; fi
  sleep 2
done
d exec "$db" pg_isready -h 127.0.0.1 -U model_platform -d model_platform >/dev/null
runtime=(--network "$network" --read-only --cap-drop ALL --security-opt no-new-privileges
         --memory 1g --cpus 2 -v "$volume:/runtime" -e MT_DATABASE_HOST="$db"
         -e MT_DATABASE_PASSWORD -e MT_ALLOWED_ORIGINS -e MT_ALLOW_BROWSER_SETUP=0 -e MT_SECURE_COOKIE=0)
phase="baseline"
run_cli "$baseline" migrate
printf '%s\n' "$admin_password" | run_cli "$baseline" cli bootstrap-admin --account release-drill   --display-name '隔离发布演练账号' --password-stdin
start_api "$baseline"
wait_ready
probe write
stop_api
d exec "$db" pg_dump --format=custom -U model_platform -d model_platform >"$save"
d exec -i "$db" pg_restore --list <"$save" >/dev/null
backup_ready=1
phase="candidate"
run_cli "$candidate" migrate
start_api "$candidate"
wait_ready
probe read
report 'Candidate served UI and authenticated sentinel with healthy schema.'
phase="dependency-drill"
bash scripts/release_dependency_drill.sh "$db" "$(port)" | tee -a "$out/summary.md"
probe read
phase="failed-release-rollback"
# Stop PostgreSQL once more while booting the candidate to simulate broken readiness.
stop_api
d stop --timeout 10 "$db" >/dev/null
start_api "$candidate"
broken=0
for ((attempt=1; attempt<=15; attempt++)); do
  if [[ "$(endpoint=readyz status -o /dev/null -w '%{http_code}' 2>/dev/null || true)" == 503 ]]; then broken=1; break; fi
  sleep 1
done
[[ "$broken" -eq 1 ]]
stop_api
rollback
backup_ready=0
report 'Injected rollout failure detected; pinned baseline and pre-release PostgreSQL snapshot restored and checked.'
