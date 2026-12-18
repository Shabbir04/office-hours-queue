#!/usr/bin/env bash
# Tests the monitoring stack against the running app (docker compose up first): Alloy,
# node_exporter and postgres_exporter push to a local Prometheus in place of Grafana
# Cloud. Checks that every metric the alerts use arrives, that every dashboard query
# runs, that the alert rules load and evaluate, and that the metrics port isn't open.
#
#   monitoring/test.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PROMETHEUS=http://localhost:9090
textfile=$(mktemp -d)
chmod 755 "$textfile"
export GRAFANA_CLOUD_PROMETHEUS_URL=http://prometheus:9090/api/v1/write
export GRAFANA_CLOUD_PROMETHEUS_USER=test GRAFANA_CLOUD_API_KEY=test
export OHQ_SCRAPE_INTERVAL=5s NODE_TEXTFILE_DIR="$textfile"
compose() {
  docker compose -f compose.yaml -f monitoring/compose.monitoring.yaml \
    -f monitoring/compose.test.yaml "$@"
}
cleanup() {
  compose rm --stop --force alloy node-exporter postgres-exporter prometheus > /dev/null 2>&1 || true
  rm -rf "$textfile"
}
trap cleanup EXIT
fail() { echo "FAILED: $*" >&2; exit 1; }

compose up --detach --wait --no-build alloy node-exporter postgres-exporter prometheus

# A backup, so its time reaches node_exporter's textfile folder; and some traffic.
METRICS_DIR="$textfile" BACKUP_DIR="$textfile/dumps" scripts/backup.sh manual > /dev/null
for _ in 1 2 3; do curl --silent --output /dev/null http://localhost:8080/api/v1/health; done
curl --silent --output /dev/null http://localhost:8080/api/v1/courses

query() {
  curl --silent --fail --get "$PROMETHEUS/api/v1/query" --data-urlencode "query=$1"
}
results() { query "$1" | jq '.data.result | length'; }

# The disk alert watches /. Docker Desktop's VM has an overlay there, which
# node_exporter skips, so on a laptop check Docker's own disk instead.
root_disk='node_filesystem_avail_bytes{mountpoint="/"}'
if grep --quiet 'Docker Desktop' <<< "$(docker info --format '{{.OperatingSystem}}')"; then
  root_disk='node_filesystem_avail_bytes{mountpoint="/var/lib/docker"}'
fi

for metric in \
  'up{job="ohq-api", instance="ohq-app"} == 1' \
  'up{job="node"} == 1' \
  'up{job="postgres"} == 1' \
  'ohq_http_requests_total{route="/api/v1/health", status="200"}' \
  'ohq_http_request_duration_seconds_bucket{le="0.3"}' \
  'ohq_database_up == 1' \
  'ohq_live_listener_up == 1' \
  'ohq_live_connections' \
  'ohq_signin_emails_total{result="failed"}' \
  'ohq_queue_wait_seconds_count' \
  'pg_up == 1' \
  'pg_database_size_bytes{datname="office_hours"}' \
  "$root_disk" \
  'node_memory_MemAvailable_bytes' \
  'ohq_backup_last_success_timestamp_seconds' \
  'ohq_backup_size_bytes'; do
  for _ in $(seq 40); do
    [ "$(results "$metric")" -gt 0 ] && break
    sleep 2
  done
  [ "$(results "$metric")" -gt 0 ] || fail "no data for $metric"
  echo "ok: $metric"
done

# Every dashboard query runs (Grafana's own variables swapped for fixed values).
# shellcheck disable=SC2016 # $__rate_interval is Grafana's, not the shell's
jq -r '.. | objects | select(has("expr")) | .expr' monitoring/dashboards/*.json \
  | sed -e 's/\$__rate_interval/1m/g' | while IFS= read -r expr; do
    [ "$(query "$expr" | jq -r .status)" = success ] || fail "dashboard query: $expr"
  done
echo "ok: all $(jq -s '[.[] | .. | objects | select(has("expr"))] | length' monitoring/dashboards/*.json) dashboard queries run"

# The alert rules load, evaluate without errors, and none fires on a healthy app.
for _ in $(seq 20); do
  rules=$(curl --silent --fail "$PROMETHEUS/api/v1/rules")
  [ "$(jq '[.data.groups[].rules[] | select(.health != "ok")] | length' <<< "$rules")" = 0 ] && break
  sleep 2
done
jq -e '[.data.groups[].rules[] | select(.health != "ok")] | length == 0' <<< "$rules" > /dev/null \
  || fail "alert rules with errors: $(jq -c '[.data.groups[].rules[] | select(.health != "ok") | {name, lastError}]' <<< "$rules")"
firing=$(jq -r '[.data.groups[].rules[] | select(.state == "firing") | .name] | join(", ")' <<< "$rules")
[ -z "$firing" ] || fail "alerts firing on a healthy app: $firing"
echo "ok: $(jq '[.data.groups[].rules[]] | length' <<< "$rules") alert rules evaluate, none firing"

# Grafana Cloud's free plan caps active series; this app sent about 2,800 when
# measured. Fail if it grows past 5,000, so a new label can't quietly use it up.
series=$(query 'count({__name__=~".+"})' | jq -r '.data.result[0].value[1]')
[ "$series" -lt 5000 ] || fail "$series series: more than the 5,000 budgeted"
echo "ok: $series series"

# The metrics port is published nowhere, and nginx doesn't pass /metrics to the API.
! docker compose port api 9464 > /dev/null 2>&1 || fail "the metrics port is published"
! grep --quiet ohq_ <<< "$(curl --silent http://localhost:8080/metrics)" || fail "nginx serves /metrics"
echo "ok: metrics stay inside Docker's network"
