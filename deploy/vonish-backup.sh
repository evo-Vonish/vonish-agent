#!/usr/bin/env bash
set -Eeuo pipefail

umask 077

readonly ROOT=/opt/vonish
readonly APP_DIR="$ROOT/app"
readonly BACKUP_ROOT="$ROOT/backups/daily"
readonly RETENTION_DAYS="${VONISH_BACKUP_RETENTION_DAYS:-14}"
readonly MIN_FREE_KB="${VONISH_BACKUP_MIN_FREE_KB:-2097152}"
readonly STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
readonly PARTIAL="$BACKUP_ROOT/.partial-$STAMP"
readonly FINAL="$BACKUP_ROOT/$STAMP"

cleanup() {
  if [[ -d "$PARTIAL" ]]; then
    rm -rf -- "$PARTIAL"
  fi
}
trap cleanup ERR INT TERM

install -d -m 0700 "$BACKUP_ROOT"
exec 9>/run/lock/vonish-backup.lock
if ! flock -n 9; then
  echo "A Vonish backup is already running; exiting."
  exit 0
fi

available_kb="$(df -Pk "$BACKUP_ROOT" | awk 'NR == 2 {print $4}')"
if [[ -z "$available_kb" || "$available_kb" -lt "$MIN_FREE_KB" ]]; then
  echo "Insufficient free space for backup: ${available_kb:-unknown} KiB available." >&2
  exit 1
fi

for required in \
  "$APP_DIR/app.env" \
  "$APP_DIR/docker-compose.app.yml" \
  "$ROOT/docker-compose.yml" \
  "$ROOT/gateway/.env"; do
  [[ -f "$required" ]] || { echo "Missing required file: $required" >&2; exit 1; }
done

install -d -m 0700 "$PARTIAL"
{
  echo "created_at=$STAMP"
  echo "hostname=$(hostname)"
  echo "app_compose_project=vonishapp"
  echo "platform_compose_project=vonish"
} > "$PARTIAL/metadata.txt"

cd "$APP_DIR"
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml \
  exec -T postgres sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "$PARTIAL/app-postgres.dump"
[[ -s "$PARTIAL/app-postgres.dump" ]]
docker compose --env-file app.env -p vonishapp -f docker-compose.app.yml \
  exec -T postgres pg_restore --list \
  < "$PARTIAL/app-postgres.dump" \
  > "$PARTIAL/app-postgres.list"

docker exec zitadel-postgres-1 sh -c \
  'pg_dumpall -U "$POSTGRES_USER"' \
  | gzip -9 > "$PARTIAL/zitadel-postgres.sql.gz"
gzip -t "$PARTIAL/zitadel-postgres.sql.gz"

cd "$ROOT"
docker compose -p vonish -f docker-compose.yml exec -T redis redis-cli SAVE \
  > "$PARTIAL/redis-save.txt"
grep -qx 'OK' "$PARTIAL/redis-save.txt"
docker compose -p vonish -f docker-compose.yml exec -T redis \
  sh -c 'test -s /data/dump.rdb && cat /data/dump.rdb' \
  > "$PARTIAL/gateway-redis.rdb"
[[ -s "$PARTIAL/gateway-redis.rdb" ]]

tar -C "$ROOT/data" -czf "$PARTIAL/app-data.tgz" \
  app-workspaces app-cache
tar -C "$ROOT" -czf "$PARTIAL/account-zitadel-config.tgz" \
  --exclude='account-zitadel/postgres-data' \
  --exclude='account-zitadel/login-build' \
  --exclude='account-zitadel/*.tgz' \
  account-zitadel
tar -C /etc/caddy -czf "$PARTIAL/caddy-config.tgz" \
  Caddyfile origin

for volume in vonishmemory_memory_core_data vonishmemory_memory_hub_data; do
  if docker volume inspect "$volume" >/dev/null 2>&1; then
    docker run --rm \
      -v "$volume:/source:ro" \
      -v "$PARTIAL:/backup" \
      --entrypoint sh redis:7-alpine \
      -c "tar -C /source -czf /backup/${volume}.tgz ."
  fi
done

install -m 0600 "$APP_DIR/app.env" "$PARTIAL/app.env"
install -m 0600 "$ROOT/gateway/.env" "$PARTIAL/gateway.env"
if [[ -f "$APP_DIR/memory.env" ]]; then
  install -m 0600 "$APP_DIR/memory.env" "$PARTIAL/memory.env"
fi
install -m 0600 "$APP_DIR/docker-compose.app.yml" "$PARTIAL/docker-compose.app.yml"
install -m 0600 "$ROOT/docker-compose.yml" "$PARTIAL/docker-compose.yml"
if [[ -f "$APP_DIR/docker-compose.memory.yml" ]]; then
  install -m 0600 "$APP_DIR/docker-compose.memory.yml" "$PARTIAL/docker-compose.memory.yml"
fi

(
  cd "$PARTIAL"
  find . -maxdepth 1 -type f ! -name SHA256SUMS -print0 \
    | sort -z \
    | xargs -0 sha256sum > SHA256SUMS
  sha256sum --check --quiet SHA256SUMS
)

mv "$PARTIAL" "$FINAL"
trap - ERR INT TERM

find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d \
  -name '20??????T??????Z' -mtime "+$RETENTION_DAYS" \
  -print -exec rm -rf -- {} +

echo "Backup completed: $FINAL"
