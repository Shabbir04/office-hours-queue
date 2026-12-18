#!/usr/bin/env bash
# Checks a running Docker Compose stack from the outside, the way a browser would:
# the web page, the API through nginx, the migrations, and a full magic-link sign-in
# with the email read from Mailpit.
#
#   docker compose up --build --detach --wait
#   scripts/smoke-test.sh
set -euo pipefail

WEB="${WEB:-http://localhost:8080}"
MAILPIT="${MAILPIT:-http://localhost:8025}"
EMAIL="smoke-test-$(date +%s)@luc.edu"
JAR="$(mktemp)"
trap 'rm -f "$JAR"' EXIT

pass() { echo "ok: $*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }
status_of() { curl --silent --output /dev/null --write-out '%{http_code}' "$@"; }
json() { python3 -c "import json, sys; print(json.load(sys.stdin)$1)"; }

grep --quiet '<title>Office Hours Queue</title>' <<< "$(curl --fail --silent "$WEB/")" || fail "web page"
pass "the web page loads"

grep --quiet '"status":"ok"' <<< "$(curl --fail --silent "$WEB/api/v1/health")" || fail "health"
pass "the API answers through nginx"

grep --quiet '(head)' <<< "$(docker compose exec -T api alembic current 2>/dev/null)" || fail "migrations"
pass "the database migrations are applied"

[ "$(status_of "$WEB/api/v1/courses")" = 401 ] || fail "/courses without sign-in"
pass "/courses needs sign-in"

[ "$(status_of -X POST -H 'Content-Type: application/json' -H 'Origin: https://evil.example' \
  -d "{\"email\": \"$EMAIL\"}" "$WEB/api/v1/auth/magic-link")" = 403 ] || fail "cross-site POST"
pass "a change sent from another website is refused"

[ "$(status_of -X POST -H 'Content-Type: application/json' -H "Origin: $WEB" \
  -d '{"email": "someone@gmail.com"}' "$WEB/api/v1/auth/magic-link")" = 422 ] || fail "gmail address"
pass "a non-luc.edu address is refused"

[ "$(status_of -X POST -H 'Content-Type: application/json' -H "Origin: $WEB" \
  -d "{\"email\": \"$EMAIL\"}" "$WEB/api/v1/auth/magic-link")" = 202 ] || fail "magic link"
token=""
for _ in $(seq 1 20); do
  # One fetch for both checks: with two, a new email could land in between.
  latest="$(curl --silent "$MAILPIT/api/v1/message/latest" || true)"
  if grep --quiet "$EMAIL" <<<"$latest"; then
    body="$(json "['Text']" <<<"$latest" 2>/dev/null || true)"
    token="$(grep --only-matching 'signin#token=[A-Za-z0-9_-]*' <<<"$body" | cut -d= -f2 || true)"
    [ -n "$token" ] && break
  fi
  sleep 0.5
done
[ -n "$token" ] || fail "no sign-in email reached Mailpit"
pass "the sign-in email arrived in Mailpit"

curl --fail --silent --cookie-jar "$JAR" -X POST -H 'Content-Type: application/json' \
  -H "Origin: $WEB" -d "{\"token\": \"$token\"}" "$WEB/api/v1/auth/verify" >/dev/null \
  || fail "verify"
[ "$(curl --fail --silent --cookie "$JAR" "$WEB/api/v1/me" | json "['email']")" = "$EMAIL" ] \
  || fail "/me after sign-in"
pass "the link signs in, and the session cookie works"

[ "$(status_of -X POST -H 'Content-Type: application/json' -H "Origin: $WEB" \
  -d "{\"token\": \"$token\"}" "$WEB/api/v1/auth/verify")" = 400 ] || fail "second use of a link"
pass "a link works only once"

echo "All smoke tests passed."
