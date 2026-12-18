#!/usr/bin/env bash
# Checks the server nginx's limit on sign-in links per client address, through the test
# proxy that deploy/test-nginx.sh starts (https://localhost:8443):
#
#   deploy/test-nginx.sh start && deploy/test-sign-in-limit.sh
#
# It asks for links for a gmail address, which the API refuses with 422 without sending
# anything, so the test sends no email and uses up no address's own limit.
set -euo pipefail

url=https://localhost:8443
fail() { echo "FAIL: $*" >&2; exit 1; }

# Start with an empty count: a restart clears nginx's limits.
docker restart ohq-nginx-test > /dev/null
for _ in $(seq 30); do
  curl --silent --insecure --fail "$url/api/v1/health" > /dev/null && break
  sleep 1
done

ask() {
  curl --silent --insecure --output "${TMPDIR:-/tmp}/ohq-sign-in-limit.json" \
    --write-out "%{http_code}" -H "Content-Type: application/json" \
    -d '{"email": "someone@gmail.com"}' "$url/api/v1/auth/magic-link"
}

# 30 at once get through. One more may, if the tokens refill while these run (one each 6 s).
for n in $(seq 30); do
  code=$(ask)
  [ "$code" = 422 ] || fail "request $n of the first 30 got $code, not the API's 422"
done
code=$(ask)
[ "$code" = 422 ] && code=$(ask)
[ "$code" = 429 ] || fail "after 31 requests, still $code instead of 429"
grep --quiet '"detail": "Too many sign-in links from your network' "${TMPDIR:-/tmp}/ohq-sign-in-limit.json" \
  || fail "the 429 isn't the JSON the page shows: $(cat "${TMPDIR:-/tmp}/ohq-sign-in-limit.json")"
echo "ok: 30 sign-in requests at once get through, then 429 with a message the page shows"

# Nothing else is limited.
for _ in $(seq 40); do
  [ "$(curl --silent --insecure --output /dev/null --write-out '%{http_code}' "$url/api/v1/health")" = 200 ] \
    || fail "the health check was limited too"
done
echo "ok: other requests aren't limited"
