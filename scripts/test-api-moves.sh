#!/usr/bin/env bash
# Replaces the API container with one at a new address, as a deploy or a restore can,
# and checks that nginx reaches the new API as soon as it's up: no 502 from an address
# nginx looked up before the new container existed.
#
# To make that certain rather than lucky:
#   - Docker gives a new container the lowest free address, usually the one the old API
#     just gave back. Placeholder containers take free addresses until one holds the old
#     API's, so the new API gets another.
#   - A request just before the new API starts makes nginx look the API up while it's
#     missing. nginx keeps that answer for the resolver's "valid" time, so the check
#     right after the API is healthy fails if that time is longer than the API's start.
#
#   docker compose up --build --detach --wait
#   scripts/test-api-moves.sh
set -euo pipefail

WEB="${WEB:-http://localhost:8080}"

pass() { echo "ok: $*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
status_of() { curl --silent --output /dev/null --max-time 5 --write-out '%{http_code}' "$@"; }
api() { docker compose ps --quiet api; }
address_of() {
  docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$1"
}

old_api="$(api)"
[ -n "$old_api" ] || fail "the API isn't running; start it with docker compose up"
old="$(address_of "$old_api")"
network="$(docker inspect --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{end}}' "$old_api")"
image="$(docker inspect --format '{{.Config.Image}}' "$old_api")"
[ "$(status_of "$WEB/api/v1/health")" = 200 ] || fail "the API doesn't answer before the test"

holders=()
cleanup() {
  [ "${#holders[@]}" -eq 0 ] || docker rm --force "${holders[@]}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker compose rm --stop --force api >/dev/null 2>&1
for _ in $(seq 1 50); do
  holder="$(docker run --detach --rm --network "$network" --entrypoint sleep "$image" 300)"
  holders+=("$holder")
  [ "$(address_of "$holder")" != "$old" ] || break
done

status_of "$WEB/api/v1/health" >/dev/null || true   # nginx looks the API up while it's gone
docker compose up --detach --wait api >/dev/null 2>&1 || fail "the new API didn't start"
status="$(status_of "$WEB/api/v1/health")"

new="$(address_of "$(api)")"
[ "$new" != "$old" ] || fail "the API kept its address ($old), so this test proved nothing"
[ "$status" = 200 ] || fail "nginx answered $status right after the API moved from $old to $new"
pass "nginx reaches the API at its new address as soon as it's up ($old -> $new)"
