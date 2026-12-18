#!/usr/bin/env bash
# shellcheck disable=SC2016 # single-quoted commands expand inside the database container
# Restores a backup made by scripts/backup.sh.
#
#   scripts/restore.sh check   BACKUP          restore into a scratch database, show
#                                              what's in it next to the live database,
#                                              then drop it. Changes nothing.
#   scripts/restore.sh replace BACKUP [--yes]  replace the live database with BACKUP.
#                                              Backs up the live one first, and stops
#                                              the API for the minute it takes.
#
# BACKUP is a file, s3://bucket/backups/NAME.dump, or "latest" (the newest in
# BACKUP_BUCKET). COMPOSE_PROJECT_NAME defaults to office-hours-queue.
set -euo pipefail

usage() { sed -n '3,13p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
fail() { echo "$*" >&2; exit 1; }

mode="${1:-}"
source="${2:-}"
confirmed="${3:-}"
[[ "$mode" =~ ^(check|replace)$ ]] && [ -n "$source" ] || usage
project="${COMPOSE_PROJECT_NAME:-office-hours-queue}"
here="$(cd "$(dirname "$0")" && pwd)"

container() {
  docker ps --all --quiet --filter "label=com.docker.compose.project=$project" \
    --filter "label=com.docker.compose.service=$1"
}
db=$(container db)
[ -n "$db" ] && [ "$(docker inspect --format '{{.State.Running}}' "$db")" = true ] \
  || fail "The $project database container isn't running."

# Run SQL as the database's owner; prints bare values, one row per line.
sql() {
  docker exec -i "$db" sh -c \
    'psql --username "$POSTGRES_USER" --dbname "$1" --no-psqlrc --tuples-only --no-align --set ON_ERROR_STOP=1' \
    sh "$1"
}
in_db() { docker exec "$db" sh -c "$1" sh "${@:2}"; }

work=$(mktemp -d)
cleanup() { rm -rf "$work"; }
trap cleanup EXIT

if [ "$source" = latest ]; then
  [ -n "${BACKUP_BUCKET:-}" ] || fail "Set BACKUP_BUCKET to use latest."
  key=$(aws s3api list-objects-v2 --bucket "$BACKUP_BUCKET" --prefix backups/ \
    --query 'sort_by(Contents, &LastModified)[-1].Key' --output text)
  [ "$key" != None ] || fail "No backups in s3://$BACKUP_BUCKET/backups/."
  source="s3://$BACKUP_BUCKET/$key"
fi
case "$source" in
  s3://*)
    echo "Downloading $source"
    aws s3 cp --only-show-errors "$source" "$work/backup.dump"
    file="$work/backup.dump"
    ;;
  *)
    [ -f "$source" ] || fail "No file at $source."
    file="$source"
    ;;
esac

# The live database's name, from the container's settings.
live=$(in_db 'printf %s "$POSTGRES_DB"')

restore_into() {
  docker exec -i "$db" sh -c \
    'pg_restore --username "$POSTGRES_USER" --dbname "$1" --no-owner --exit-on-error' sh "$1" < "$file"
}

row_counts() {
  local tables table
  tables=$(echo "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1;" | sql "$1")
  for table in $tables; do
    printf '%s %s\n' "$table" "$(echo "SELECT count(*) FROM \"$table\";" | sql "$1")"
  done
}

if [ "$mode" = check ]; then
  scratch="restore_check_$$"
  trap 'in_db "dropdb --username \"\$POSTGRES_USER\" --if-exists \"\$1\"" "$scratch"; cleanup' EXIT
  in_db 'createdb --username "$POSTGRES_USER" "$1"' "$scratch"
  restore_into "$scratch"
  revision=$(echo "SELECT version_num FROM alembic_version;" | sql "$scratch")
  [ -n "$revision" ] || fail "The backup restored, but has no migration version."
  echo "The backup restores. Migration: $revision"
  printf '\n%-28s %10s %10s\n' table backup "live now"
  join -a 1 -e - -o 0,1.2,2.2 <(row_counts "$scratch") <(row_counts "$live") \
    | while read -r table in_backup in_live; do
        printf '%-28s %10s %10s\n' "$table" "$in_backup" "$in_live"
      done
  exit 0
fi

if [ "$confirmed" != --yes ]; then
  read -r -p "This replaces the live database ($live). Type its name to go on: " answer
  [ "$answer" = "$live" ] || fail "Stopped; nothing changed."
fi

echo "Backing up the live database first"
"$here/backup.sh" before-restore

api=$(container api)
if [ -n "$api" ]; then
  echo "Stopping the API"
  docker stop "$api" > /dev/null
fi
echo "Replacing $live"
in_db 'dropdb --username "$POSTGRES_USER" --force "$1" && createdb --username "$POSTGRES_USER" "$1"' "$live"
restore_into "$live"

if [ -n "$api" ]; then
  echo "Starting the API"
  docker start "$api" > /dev/null
  for _ in $(seq 60); do
    [ "$(docker inspect --format '{{.State.Health.Status}}' "$api")" = healthy ] && break
    sleep 2
  done
  [ "$(docker inspect --format '{{.State.Health.Status}}' "$api")" = healthy ] \
    || fail "The API didn't come back healthy. See: docker logs $api"
fi
echo "Restored $source into $live."
