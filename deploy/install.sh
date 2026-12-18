#!/usr/bin/env bash
# Installs one version on the server. The deploy workflow runs it as root through SSM,
# from the release's own folder:
#
#   /opt/ohq/releases/<commit>/deploy/install.sh <commit>
#
# Safe to run again: each step checks what is already there. To roll back, run the
# deploy workflow with an older commit.
set -euo pipefail

version="${1:?Usage: install.sh <git commit>}"
release="$(cd "$(dirname "$0")/.." && pwd)"
app=/opt/ohq
project=office-hours-queue

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nDeploy failed: %s\n' "$*" >&2; exit 1; }

# One install at a time: a second deploy waits for the first to finish.
exec 9> /run/ohq-deploy.lock
flock 9

# The first boot may still be installing Docker and nginx.
cloud-init status --wait > /dev/null || true

say "Reading settings from SSM Parameter Store"
imds_token=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token \
  -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
AWS_DEFAULT_REGION=$(curl -fsS -H "X-aws-ec2-metadata-token: $imds_token" \
  http://169.254.169.254/latest/meta-data/placement/region)
export AWS_DEFAULT_REGION
settings=$(aws ssm get-parameters-by-path --path /ohq/ --with-decryption \
  --query 'Parameters[].{name: Name, value: Value}' --output json)
setting() { jq -r --arg name "/ohq/$1" '.[] | select(.name == $name) | .value' <<< "$settings"; }

domain=$(setting domain)
email=$(setting letsencrypt_email)
bucket=$(setting backup_bucket)
registry=$(setting ecr_registry)
smtp_username=$(setting smtp_username)
# Google shows app passwords in groups of four; the spaces aren't part of it.
smtp_password=$(setting smtp_password | tr -d ' ')
mail_from=$(setting mail_from)
grafana_url=$(setting grafana_cloud_prometheus_url)
grafana_user=$(setting grafana_cloud_prometheus_user)
grafana_key=$(setting grafana_cloud_api_key)

[[ "$domain" =~ ^[a-z0-9.-]+$ ]] || fail "/ohq/domain is missing. Run terraform apply in infra/aws."
[ -n "$registry" ] && [ -n "$bucket" ] && [ -n "$email" ] \
  || fail "/ohq/ settings are missing. Run terraform apply in infra/aws."

say "Writing $app/.env"
umask 077
mkdir -p "$app"
password=""
if [ -f "$app/.env" ]; then
  password=$(sed -n 's/^POSTGRES_PASSWORD=//p' "$app/.env")
fi
# Made once, on the first deploy, and kept: the database was created with it.
[ -n "$password" ] || password=$(openssl rand -hex 24)
smtp_host=""
if [ -n "$smtp_username" ] && [ -n "$smtp_password" ]; then
  smtp_host=smtp.gmail.com
else
  echo "No Gmail app password in SSM yet: sign-in links will go to the API's log."
fi
files=(-f "$release/compose.yaml" -f "$release/deploy/compose.prod.yaml")
monitoring=""
if [ -n "$grafana_url" ] && [ -n "$grafana_user" ] && [ -n "$grafana_key" ]; then
  files+=(-f "$release/monitoring/compose.monitoring.yaml")
  monitoring="GRAFANA_CLOUD_PROMETHEUS_URL=$grafana_url
GRAFANA_CLOUD_PROMETHEUS_USER=$grafana_user
GRAFANA_CLOUD_API_KEY=$grafana_key
OHQ_INSTANCE=$domain"
  echo "Sending metrics to Grafana Cloud."
else
  echo "No Grafana Cloud settings in SSM yet: metrics stay on the server."
fi
cat > "$app/.env.new" <<ENV
POSTGRES_PASSWORD=$password
APP_URL=https://$domain
APP_VERSION=$version
API_IMAGE=$registry/ohq-api:$version
WEB_IMAGE=$registry/ohq-web:$version
COMPOSE_PROFILES=
SMTP_HOST=$smtp_host
SMTP_USERNAME=$smtp_username
SMTP_PASSWORD=$smtp_password
MAIL_FROM=${mail_from:-Office Hours Queue <$smtp_username>}
$monitoring
ENV
mv "$app/.env.new" "$app/.env"
printf 'BACKUP_BUCKET=%s\nAWS_DEFAULT_REGION=%s\n' "$bucket" "$AWS_DEFAULT_REGION" > "$app/backup.env"
umask 022
# Backups leave their time here for node_exporter (the "backup missed" alert).
mkdir -p /var/lib/node_exporter/textfile

compose() {
  docker compose --project-name "$project" --env-file "$app/.env" "${files[@]}" "$@"
}

say "Pulling version $version"
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry" > /dev/null
compose pull --quiet

db=$(docker ps --quiet --filter "label=com.docker.compose.project=$project" \
  --filter "label=com.docker.compose.service=db")
if [ -n "$db" ]; then
  say "Backing up the database before the update"
  BACKUP_BUCKET="$bucket" "$release/scripts/backup.sh" pre-deploy
fi

say "Starting version $version"
# The API brings the tables up to date (alembic upgrade head) before it starts.
compose up --detach --wait --wait-timeout 180 --no-build --remove-orphans

say "Setting up nginx and HTTPS for $domain"
site=/etc/nginx/sites-available/ohq
rm -f /etc/nginx/sites-enabled/default
ln -sfn "$site" /etc/nginx/sites-enabled/ohq
if [ ! -f "/etc/letsencrypt/live/$domain/fullchain.pem" ]; then
  sed "s/__DOMAIN__/$domain/g" "$release/deploy/nginx-http.conf" > "$site"
  nginx -t && systemctl reload nginx
  certbot certonly --webroot --webroot-path /var/www/certbot --domain "$domain" \
    --email "$email" --agree-tos --no-eff-email --non-interactive \
    || fail "Let's Encrypt couldn't check $domain. Does DuckDNS point it at this server?"
fi
sed "s/__DOMAIN__/$domain/g" "$release/deploy/nginx-https.conf" > "$site"
nginx -t
systemctl reload nginx
# certbot's timer renews the certificate; nginx must reload to use the new one.
mkdir -p /etc/letsencrypt/renewal-hooks/deploy
printf '#!/bin/sh\nsystemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/reload-nginx
chmod 755 /etc/letsencrypt/renewal-hooks/deploy/reload-nginx

say "Checking https://$domain"
health=$(curl -fsS --retry 10 --retry-delay 3 --retry-all-errors \
  --resolve "$domain:443:127.0.0.1" "https://$domain/api/v1/health") \
  || fail "the site didn't answer over HTTPS"
echo "$health"
jq -e --arg version "$version" '.version == $version' <<< "$health" > /dev/null \
  || fail "the site answers, but not with version $version"

# Only now does "current" move, so the backup timer always uses a version that worked.
ln -sfn "$release" "$app/current"

say "Scheduling the nightly backup"
install -m 644 "$release/deploy/ohq-backup.service" "$release/deploy/ohq-backup.timer" \
  /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ohq-backup.timer
systemctl list-timers ohq-backup.timer --no-pager

say "Cleaning up"
# Keep the last 5 releases and any image used in the last 10 days, for rollbacks.
find "$app/releases" -mindepth 1 -maxdepth 1 -type d -printf '%T@ %p\n' \
  | sort -rn | tail -n +6 | cut -d' ' -f2- | xargs -r rm -rf --
docker image prune --all --force --filter "until=240h" > /dev/null

say "Version $version is live at https://$domain"
