#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
environment=oracle
if [[ "${1:-}" = --environment ]]; then environment="${2:-}"; shift 2; fi
if [[ $# -ne 2 || ! "$environment" =~ ^(local|oracle)$ ]]; then echo 'Uso: scripts/restore.sh [--environment local|oracle] copia.ppbackup archivo-privado-con-BACKUP_KEY'; exit 1; fi
echo 'Restauración sobre una instalación de staging separada. Mantén una copia actual.'
read -r -p 'Escribe RESTAURAR_AUDITADA: ' confirmation
if [ "$confirmation" != RESTAURAR_AUDITADA ]; then echo 'Cancelado'; exit 1; fi
archive=$(realpath "$1")
export BACKUP_KEY=$(cat "$2")
public_env=.env.cloud;private_env=.env.private;public_config=connections.cloud.json;private_config=connections.private.json
if [ "$environment" = local ]; then
  public_env=.env.localdocker;private_env=.env.local.private;public_config=connections.local.cloud.json;private_config=connections.local.private.json
  dc=(docker compose --env-file "$public_env" -f compose.local.yaml)
else
  dc=(docker compose --env-file "$public_env" -f compose.cloud.yaml)
  if [[ -f "$private_env" || -f "$private_config" ]]; then
    [[ -f "$private_env" && -f "$private_config" ]] || { echo 'Configuración privada incompleta.'; exit 1; }
    if [ "${CHATBOT_COMPOSE_MODE:-legacy}" = api ]; then dc+=(-f compose.api.yaml); else dc+=(-f compose.final.yaml); fi
  fi
fi
dc+=(--profile admin)
work=$(mktemp -d "$PWD/.restore-XXXXXX")
trap 'rm -rf "$work"' EXIT
cp "$archive" "$work/copy.ppbackup"
"${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -e BACKUP_KEY -v "$work:/backup-work" ingress python -m cloud.backup_crypto decrypt /backup-work/copy.ppbackup /backup-work/plain.tar
"${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$work:/backup-work" ingress python -m cloud.backup_crypto unpack /backup-work/plain.tar /backup-work/restored
"${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$work:/backup-work" ingress python -m cloud.f1_restore_validate /backup-work/restored
scope=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["scope"])' "$work/restored/backup-manifest.json")
archive_environment=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("environment","oracle"))' "$work/restored/backup-manifest.json")
if [ "$archive_environment" != "$environment" ]; then echo 'Copia de otro entorno: usar migración revisada, no restaurar configuración local sobre Oracle o al revés.'; exit 1; fi
if [ "$scope" = V2_FULL ] && [ ! -f "$private_env" ]; then echo 'Inicializa primero una instalación V2 de staging (env/config privadas) antes de restaurar.'; exit 1; fi
if [ "$scope" = F1_CLOUD_ONLY ] && [ -f "$private_env" ]; then echo 'No mezclar una copia F1 parcial con una instalación V2. Restaura en staging F1 independiente.'; exit 1; fi
running=()
while IFS= read -r service; do
  case "$service" in
    migrator) echo 'Migración en curso: no restaurar hasta que termine.'; exit 1;;
    ingress|receiver|admin|private-worker) running+=("$service");;
  esac
done < <("${dc[@]}" ps --status running --services)
if [ ${#running[@]} -gt 0 ]; then "${dc[@]}" stop "${running[@]}"; fi
"${dc[@]}" exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges --exit-on-error --single-transaction' < "$work/restored/db.dump"
"${dc[@]}" run --rm --no-deps -T --user 10001:10001 ingress python -m cloud.backup_crypto replace-data-stdin - /data < "$work/restored/app-data.tar"
"${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$PWD:/restore-project" -v "$work:/backup-work" ingress python -m cloud.backup_crypto merge-env /backup-work/restored/.env.cloud /restore-project/"$public_env"
cp "$work/restored/connections.cloud.json" "$public_config"
if [ "$scope" = V2_FULL ]; then
  "${dc[@]}" run --rm --no-deps -T --user 10001:10001 private-worker python -m cloud.backup_crypto replace-data-stdin - /private < "$work/restored/private-data.tar"
  "${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -v "$PWD:/restore-project" -v "$work:/backup-work" ingress python -m cloud.backup_crypto merge-env /backup-work/restored/.env.private /restore-project/"$private_env"
  cp "$work/restored/connections.private.json" "$private_config"
fi
if [ "$(id -u)" = 0 ]; then chown 10001:10001 "$public_config"; if [ "$scope" = V2_FULL ]; then chown 10001:10001 "$private_config"; fi; fi
chmod 600 "$public_config"
if [ "$scope" = V2_FULL ]; then chmod 600 "$private_config"; fi
# Globals/ACL are intentionally not trusted from backup. Reapply current roles.
"${dc[@]}" run --rm --no-deps -T migrator
echo 'Restaurado sin reiniciar escritores y con envíos desactivados. Verifica claves, roles, TLS/CA privada y datos antes de arrancar.'
echo 'No habilites CHATBOT_SEND_ENABLED hasta reconciliar acciones externas pendientes o inciertas.'
