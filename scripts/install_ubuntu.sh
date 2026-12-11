#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if ! command -v docker >/dev/null; then
  echo 'Instala Docker Engine y Compose desde https://docs.docker.com/engine/install/ubuntu/'
  exit 1
fi
docker compose version >/dev/null
if [ ! -f .env.cloud ]; then
  echo 'Configura primero: python3 scripts/configure_f1.py --domain TU_DOMINIO --companies ID --from-date FECHA_ISO'
  exit 1
fi
python3 scripts/preflight_f1.py
printf '%s\n' 'Preparación comprobada. No se inició ningún servicio ni envío.'
printf '%s\n' 'Sigue INSTALACION_ORACLE.md para fijar imágenes, configurar y validar el piloto.'
