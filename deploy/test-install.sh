#!/usr/bin/env bash
# Rehearses deploy/install.sh in an Ubuntu 24.04 container, the server's system, with
# its real nginx, bash, jq and flock, and fake aws, docker, certbot and systemctl that
# record what they're asked to do. It installs twice, a first deploy and a redeploy,
# and checks what each leaves behind.
#
#   deploy/test-install.sh
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
exec docker run --rm -i -v "$root:/repo:ro" ubuntu:24.04 bash -s <<'INSIDE'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq > /dev/null
apt-get install -y -qq --no-install-recommends nginx jq openssl > /dev/null 2>&1

mkdir -p /fake /var/www/certbot
cat > /fake/fake <<'FAKE'
#!/bin/bash
# One fake for many commands: it logs each call, then answers like the real one.
name=$(basename "$0")
echo "$name $*" >> /tmp/calls
case "$name $*" in
  "cloud-init status"*) ;;
  "curl -fsS -X PUT"*) echo token ;;
  "curl"*placement/region*) echo us-east-2 ;;
  "curl"*/api/v1/health*) printf '{"status":"ok","version":"%s"}\n' "$(sed -n 's/^APP_VERSION=//p' /opt/ohq/.env)" ;;
  "aws ssm get-parameters-by-path"*)
    cat <<'JSON'
[{"name": "/ohq/domain", "value": "ohq-test.duckdns.org"},
 {"name": "/ohq/letsencrypt_email", "value": "admin@example.com"},
 {"name": "/ohq/backup_bucket", "value": "ohq-backups-123-us-east-2"},
 {"name": "/ohq/ecr_registry", "value": "123.dkr.ecr.us-east-2.amazonaws.com"},
 {"name": "/ohq/smtp_username", "value": "queue@gmail.com"},
 {"name": "/ohq/smtp_password", "value": "abcd efgh ijkl mnop"}]
JSON
    if [ -f /tmp/grafana-on ]; then
      echo '[{"name": "/ohq/grafana_cloud_prometheus_url", "value": "https://prometheus.example/api/prom/push"},'
      echo ' {"name": "/ohq/grafana_cloud_prometheus_user", "value": "123456"},'
      echo ' {"name": "/ohq/grafana_cloud_api_key", "value": "glc_secret"}]'
    fi
    ;;
  "aws ecr get-login-password"*) echo secret ;;
  "docker login"*) cat > /dev/null ;;
  "docker ps"*) [ -f /tmp/db-running ] && echo db123 ;;
  "docker exec -i"*) cat > /dev/null ;;
  "docker exec"*pg_dump*) echo "PGDMP fake dump" ;;
  "docker compose"*" up "*) touch /tmp/db-running ;;
  "certbot certonly"*)
    domain=$(sed 's/.*--domain \([^ ]*\).*/\1/' <<< "$*")
    mkdir -p "/etc/letsencrypt/live/$domain"
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$domain" \
      -keyout "/etc/letsencrypt/live/$domain/privkey.pem" \
      -out "/etc/letsencrypt/live/$domain/fullchain.pem" 2> /dev/null ;;
esac
exit 0
FAKE
chmod +x /fake/fake
for command in aws docker certbot systemctl cloud-init curl; do ln -s fake "/fake/$command"; done
export PATH="/fake:$PATH"

pass() { echo "ok: $*"; }
fail() { echo "FAILED: $*" >&2; exit 1; }

deploy() {
  local version=$1
  mkdir -p "/opt/ohq/releases/$version"
  cp -R /repo/compose.yaml /repo/deploy /repo/scripts /repo/monitoring "/opt/ohq/releases/$version/"
  : > /tmp/calls
  "/opt/ohq/releases/$version/deploy/install.sh" "$version" > "/tmp/out-$version" 2>&1 \
    || { cat "/tmp/out-$version"; fail "install.sh $version"; }
}

first=1111111111111111111111111111111111111111
deploy $first
grep -q "^POSTGRES_PASSWORD=[0-9a-f]\{48\}$" /opt/ohq/.env || fail "a database password"
password=$(grep ^POSTGRES_PASSWORD= /opt/ohq/.env)
grep -qx "APP_URL=https://ohq-test.duckdns.org" /opt/ohq/.env || fail "APP_URL"
grep -qx "API_IMAGE=123.dkr.ecr.us-east-2.amazonaws.com/ohq-api:$first" /opt/ohq/.env || fail "API_IMAGE"
grep -qx "SMTP_HOST=smtp.gmail.com" /opt/ohq/.env || fail "Gmail on when its password is set"
grep -qx "SMTP_PASSWORD=abcdefghijklmnop" /opt/ohq/.env || fail "app password without spaces"
[ "$(stat -c %a /opt/ohq/.env)" = 600 ] || fail ".env readable only by root"
pass "first deploy writes .env"
grep -q "certbot certonly --webroot --webroot-path /var/www/certbot --domain ohq-test.duckdns.org --email admin@example.com" /tmp/calls \
  || fail "asks Let's Encrypt for a certificate"
grep -q "listen 443 ssl" /etc/nginx/sites-available/ohq || fail "HTTPS site"
[ ! -e /etc/nginx/sites-enabled/default ] || fail "default site removed"
nginx -t 2> /tmp/nginx-t || { cat /tmp/nginx-t; fail "nginx -t"; }
pass "certificate requested; Ubuntu's nginx accepts the HTTPS site"
grep -q "docker compose --project-name office-hours-queue --env-file /opt/ohq/.env -f /opt/ohq/releases/$first/compose.yaml -f /opt/ohq/releases/$first/deploy/compose.prod.yaml up --detach --wait" /tmp/calls \
  || fail "compose up with the production file"
! grep -q "pg_dump" /tmp/calls || fail "no backup before the database exists"
[ "$(readlink /opt/ohq/current)" = "/opt/ohq/releases/$first" ] || fail "current points at the release"
[ -f /etc/systemd/system/ohq-backup.timer ] && grep -q "enable --now ohq-backup.timer" /tmp/calls || fail "backup timer"
grep -qx "BACKUP_BUCKET=ohq-backups-123-us-east-2" /opt/ohq/backup.env || fail "backup.env"
pass "starts the app, points current at it, schedules backups"
! grep -q "compose.monitoring.yaml" /tmp/calls || fail "no monitoring without Grafana Cloud settings"
! grep -q "GRAFANA" /opt/ohq/.env || fail "no Grafana settings in .env yet"
[ -d /var/lib/node_exporter/textfile ] || fail "folder for the backup metric"
pass "without Grafana Cloud settings, monitoring stays off"

second=2222222222222222222222222222222222222222
touch /tmp/grafana-on
deploy $second
[ "$(grep ^POSTGRES_PASSWORD= /opt/ohq/.env)" = "$password" ] || fail "keeps the database password"
! grep -q "certbot" /tmp/calls || fail "no new certificate when one exists"
grep -q "docker exec .*pg_dump" /tmp/calls || fail "backs up before updating"
ls /var/backups/ohq/*-pre-deploy.dump > /dev/null || fail "pre-deploy backup file"
grep -q "aws s3 cp --only-show-errors .*s3://ohq-backups-123-us-east-2/backups/" /tmp/calls || fail "uploads the backup"
[ "$(readlink /opt/ohq/current)" = "/opt/ohq/releases/$second" ] || fail "current moves to the new release"
grep -q "is live at https://ohq-test.duckdns.org" "/tmp/out-$second" || fail "says it's live"
pass "redeploy keeps the password and certificate, backs up first, moves current"
grep -q -- "-f /opt/ohq/releases/$second/monitoring/compose.monitoring.yaml up --detach" /tmp/calls \
  || fail "monitoring added once Grafana Cloud settings exist"
grep -qx "GRAFANA_CLOUD_API_KEY=glc_secret" /opt/ohq/.env || fail "Grafana key in .env"
grep -qx "OHQ_INSTANCE=ohq-test.duckdns.org" /opt/ohq/.env || fail "instance named after the site"
pass "with Grafana Cloud settings, monitoring starts"
INSIDE
