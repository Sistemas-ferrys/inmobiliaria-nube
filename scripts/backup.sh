#!/usr/bin/env bash
# Maintenance only. Never mounted into a public application container.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
environment=oracle
if [[ "${1:-}" = --environment ]]; then
  environment="${2:-}"; shift 2
fi
[[ $# -eq 0 && "$environment" =~ ^(local|oracle)$ ]] || { echo 'Uso: scripts/backup.sh [--environment local|oracle]'; exit 1; }
public_env=.env.cloud;private_env=.env.private;public_config=connections.cloud.json;private_config=connections.private.json
scope=F1_CLOUD_ONLY
if [ "$environment" = local ]; then
  public_env=.env.localdocker;private_env=.env.local.private;public_config=connections.local.cloud.json;private_config=connections.local.private.json
  dc=(docker compose --env-file "$public_env" -f compose.local.yaml)
  scope=V2_FULL
else
  dc=(docker compose --env-file "$public_env" -f compose.cloud.yaml)
fi
if [[ -f "$private_env" || -f "$private_config" || "$environment" = local ]]; then
  [[ -f "$private_env" && -f "$private_config" ]] || { echo 'Configuración privada incompleta; no crear una copia parcial.'; exit 1; }
  if [ "$environment" = oracle ]; then if [ "${CHATBOT_COMPOSE_MODE:-legacy}" = api ]; then dc+=(-f compose.api.yaml); else dc+=(-f compose.final.yaml); fi; fi
  scope=V2_FULL
fi
[[ -f "$public_env" && -f "$public_config" ]] || { echo 'Configuración pública ausente; no crear una copia parcial.'; exit 1; }
dc+=(--profile admin)
folder="${BACKUP_DIRECTORY:-$PWD/backups-auditada}"
mkdir -p "$folder"
work=$(mktemp -d "$folder/.work-XXXXXX")
running=()
while IFS= read -r service; do
  case "$service" in
    migrator) echo 'Migración en curso: no iniciar una copia hasta que termine.'; exit 1;;
    ingress|receiver|admin|private-worker) running+=("$service");;
  esac
done < <("${dc[@]}" ps --status running --services)
cleanup() {
  if [ ${#running[@]} -gt 0 ]; then "${dc[@]}" start "${running[@]}" >/dev/null 2>&1 || true; fi
  rm -rf "$work"
}
trap cleanup EXIT
if [ ${#running[@]} -gt 0 ]; then "${dc[@]}" stop "${running[@]}"; fi
"${dc[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc --no-owner --no-privileges' > "$work/db.dump"
"${dc[@]}" run --rm --no-deps -T --user 10001:10001 ingress tar -cf - -C /data . > "$work/app-data.tar"
cp "$public_env" "$work/.env.cloud"
cp "$public_config" "$work/connections.cloud.json"
files=(db.dump app-data.tar .env.cloud connections.cloud.json backup-manifest.json)
if [ "$scope" = V2_FULL ]; then
  "${dc[@]}" run --rm --no-deps -T --user 10001:10001 private-worker tar -cf - -C /private . > "$work/private-data.tar"
  cp "$private_env" "$work/.env.private"
  cp "$private_config" "$work/connections.private.json"
  files+=(private-data.tar .env.private connections.private.json)
fi
printf '{"scope":"%s","environment":"%s","version":"auditada-v2","tls":"renew_and_verify_private_CA_on_restore"}\n' "$scope" "$environment" > "$work/backup-manifest.json"
tar -cf "$work/plain.tar" -C "$work" "${files[@]}"
export BACKUP_KEY=$(python3 -c 'import sys; from pathlib import Path; values=dict(line.split("=",1) for line in Path(sys.argv[1]).read_text().splitlines() if line and not line.startswith("#") and "=" in line); print(values["BACKUP_KEY"],end="")' "$public_env")
stamp=$(date -u +%Y%m%dT%H%M%SZ)
"${dc[@]}" run --rm --no-deps -T --user "$(id -u):$(id -g)" -e BACKUP_KEY -v "$work:/backup-work" ingress python -m cloud.backup_crypto encrypt /backup-work/plain.tar "/backup-work/$stamp.ppbackup"
mv "$work/$stamp.ppbackup" "$folder/$stamp.ppbackup"
printf 'Copia cifrada %s creada: %s\n' "$scope" "$folder/$stamp.ppbackup"
printf '%s\n' 'La copia local no protege de pérdida del VPS: copiar fuera y ensayar restore antes del piloto.'
find "$folder" -maxdepth 1 -type f -name '*.ppbackup' -mtime +7 -delete
