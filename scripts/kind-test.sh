#!/usr/bin/env bash
# Tests the app on the kind cluster that scripts/kind-up.sh made:
#   1. the Playwright tests, through the Ingress at http://localhost:8088
#   2. the database pod is deleted; Kubernetes makes a new one on the same volume,
#      and everything the tests made is still there
#   3. the Playwright tests again, against the new database pod
#
#   scripts/kind-up.sh && scripts/kind-test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

NAMESPACE="${NAMESPACE:-ohq}"
export E2E_BASE_URL=http://localhost:8088
export MAILPIT_URL=http://localhost:8025

pass() { echo "ok: $*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
users() {
  kubectl exec --namespace "$NAMESPACE" ohq-postgres-0 -- \
    psql --username office_hours --dbname office_hours --tuples-only --no-align \
    --command 'SELECT count(*) FROM users'
}

# Mailpit isn't on the Ingress, so the tests reach it through a port-forward.
kubectl port-forward --namespace "$NAMESPACE" service/ohq-mailpit 8025:8025 >/dev/null &
forward=$!
trap 'kill "$forward" 2>/dev/null || true' EXIT
for _ in $(seq 1 20); do
  curl --silent --fail --output /dev/null "$MAILPIT_URL/readyz" && break
  sleep 0.5
done

[ "$(curl --silent "$E2E_BASE_URL/api/v1/health")" != "" ] || fail "the app doesn't answer at $E2E_BASE_URL"
(cd frontend && npx playwright test)
pass "Playwright through the Ingress"

before="$(users)"
[ "$before" -gt 0 ] || fail "the tests left no users in the database"
kubectl delete pod --namespace "$NAMESPACE" ohq-postgres-0 --wait=true >/dev/null
kubectl wait --namespace "$NAMESPACE" --for=condition=Ready pod/ohq-postgres-0 --timeout=120s >/dev/null
after="$(users)"
[ "$after" = "$before" ] || fail "the database had $before users before its pod was replaced and $after after"
pass "the data survives a new database pod ($after users)"

# The API's live-update listener reconnects to the new database pod by itself, after up to
# 30 seconds of backing off. Its own metric says when it's back.
listening() {
  local metrics
  metrics="$(kubectl exec --namespace "$NAMESPACE" deploy/ohq-api -- python -c \
    "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:9464/metrics').read().decode())" \
    2>/dev/null)" || return 1
  grep --quiet '^ohq_live_listener_up 1' <<<"$metrics"
}
for _ in $(seq 1 60); do
  listening && break
  sleep 1
done
listening || fail "the API didn't start listening to the new database pod within a minute"
pass "the API listens for queue changes again"
(cd frontend && npx playwright test)
pass "Playwright again, against the new database pod"
