#!/usr/bin/env bash
# Tests the server's nginx configs on your laptop or in CI, with nginx 1.24 (the
# version Ubuntu 24.04 runs) and a throwaway self-signed certificate:
#
#   deploy/test-nginx.sh start   check both configs, then serve the running Compose
#                                stack at https://localhost:8443 the way the server does
#   deploy/test-nginx.sh stop    remove the test proxy
#
# For a full run through HTTPS, the API must accept that origin; then run Playwright:
#   APP_URL=https://localhost:8443 docker compose up --detach --wait api
#   E2E_BASE_URL=https://localhost:8443 E2E_IGNORE_HTTPS_ERRORS=1 npm run e2e
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
image=nginx:1.24-alpine
name=ohq-nginx-test
network=office-hours-queue_default
work="${TMPDIR:-/tmp}/ohq-nginx-test"

if [ "${1:-}" = stop ]; then
  docker rm --force "$name" > /dev/null 2>&1 || true
  rm -rf "$work"
  exit 0
fi
[ "${1:-}" = start ] || { sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }

rm -rf "$work"
mkdir -p "$work/live/localhost" "$work/webroot"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -keyout "$work/live/localhost/privkey.pem" -out "$work/live/localhost/fullchain.pem" 2> /dev/null
chmod 644 "$work/live/localhost/privkey.pem"

# On the server nginx reaches the web container at 127.0.0.1:8080; here, by its name.
for conf in http https; do
  sed -e 's/__DOMAIN__/localhost/g' -e 's|http://127.0.0.1:8080|http://web:8080|' \
    "$here/nginx-$conf.conf" > "$work/$conf.conf"
done

check() {
  docker run --rm --network "$network" \
    -v "$work/$1.conf:/etc/nginx/conf.d/default.conf:ro" \
    -v "$work/live:/etc/letsencrypt/live:ro" \
    --entrypoint nginx "$image" -t -q
}
docker pull --quiet "$image" > /dev/null
check http && echo "ok: nginx-http.conf"
check https && echo "ok: nginx-https.conf"

docker rm --force "$name" > /dev/null 2>&1 || true
docker run --detach --name "$name" --network "$network" -p 127.0.0.1:8443:443 \
  -v "$work/https.conf:/etc/nginx/conf.d/default.conf:ro" \
  -v "$work/live:/etc/letsencrypt/live:ro" \
  -v "$work/webroot:/var/www/certbot:ro" \
  "$image" > /dev/null

for _ in $(seq 30); do
  curl --silent --insecure --fail https://localhost:8443/api/v1/health > /dev/null && break
  sleep 1
done
headers=$(curl --silent --insecure --fail --dump-header - --output /dev/null https://localhost:8443/)
grep --quiet --ignore-case '^strict-transport-security: max-age=31536000' <<< "$headers" \
  || { echo "No HSTS header" >&2; exit 1; }
grep --quiet '^HTTP/2 200' <<< "$headers" || { echo "Not HTTP/2" >&2; exit 1; }
echo "ok: https://localhost:8443 serves the app over HTTP/2 with HSTS"
