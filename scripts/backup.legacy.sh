#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
folder="${BACKUP_DIRECTORY:-$PWD/backups}"
mkdir -p "$folder"
work=$(mktemp -d "$folder/.work-XXXXXX")
running=$(docker compose --env-file .env -f compose.legacy.yaml --profile captacion ps --status running --services | sed -n "/^web$/p; /^worker$/p; /^capture$/p")
cleanup() { if [ -n "$running" ]; then docker compose --env-file .env -f compose.legacy.yaml --profile captacion start $running >/dev/null 2>&1 || true; fi; rm -rf "$work"; }
trap cleanup EXIT
docker compose --env-file .env -f compose.legacy.yaml --profile captacion stop web worker capture
docker compose --env-file .env -f compose.legacy.yaml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges' > "$work/db.dump"
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user 0 -v "$work:/backup-work" web tar -cf /backup-work/app-data.tar -C /data .
cp .env "$work/.env"
cp connections.json "$work/connections.json"
tar -cf "$work/plain.tar" -C "$work" db.dump app-data.tar .env connections.json
stamp=$(date -u +%Y%m%dT%H%M%SZ)
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$work:/backup-work" web python -m cloud.backup_crypto encrypt /backup-work/plain.tar "/backup-work/$stamp.ppbackup"
mv "$work/$stamp.ppbackup" "$folder/$stamp.ppbackup"
echo "Copia cifrada creada: $folder/$stamp.ppbackup"
find "$folder" -maxdepth 1 -type f -name '*.ppbackup' -mtime +7 -delete
