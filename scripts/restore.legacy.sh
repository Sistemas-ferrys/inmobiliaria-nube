#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
if [ $# -ne 2 ]; then echo 'Uso: scripts/restore.sh copia.ppbackup archivo-privado-con-BACKUP_KEY'; exit 1; fi
echo 'La restauración sustituye datos de ESTA instalación. Mantén una copia actual antes de continuar.'
read -r -p 'Escribe RESTAURAR para continuar: ' confirmation
if [ "$confirmation" != RESTAURAR ]; then echo 'Cancelado'; exit 1; fi
archive=$(realpath "$1")
export BACKUP_KEY=$(cat "$2")
work=$(mktemp -d "$PWD/.restore-XXXXXX")
trap 'rm -rf "$work"' EXIT
cp "$archive" "$work/copy.ppbackup"
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user "$(id -u):$(id -g)" -e BACKUP_KEY -v "$work:/backup-work" web python -m cloud.backup_crypto decrypt /backup-work/copy.ppbackup /backup-work/plain.tar
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$work:/backup-work" web python -m cloud.backup_crypto unpack /backup-work/plain.tar /backup-work/restored
docker compose --env-file .env -f compose.legacy.yaml --profile captacion stop web worker capture
docker compose --env-file .env -f compose.legacy.yaml exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges' < "$work/restored/db.dump"
# The authenticated archive has been validated; safely restore auxiliary files.
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user 0 -v "$work:/backup-work" web python -m cloud.backup_crypto replace-data /backup-work/restored/app-data.tar /data
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user 0 web chown -R 10001:10001 /data
docker compose --env-file .env -f compose.legacy.yaml run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$PWD:/restore-project" -v "$work:/backup-work" web python -m cloud.backup_crypto merge-env /backup-work/restored/.env /restore-project/.env
cp "$work/restored/connections.json" connections.json
if [ "$(id -u)" = 0 ]; then chown 10001:10001 connections.json; fi
chmod 600 connections.json
echo 'Copia restaurada. SEND_ENABLED=false. Revisa dominio, conexiones y resultados inciertos antes de activar envíos.'
echo 'Arranca: docker compose --env-file .env -f compose.legacy.yaml up -d --force-recreate web worker'
