#!/usr/bin/env bash
# Preparation only. No root package changes and no public service activation.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
command -v docker >/dev/null || { echo 'Instala Docker Engine y Compose v2 según la documentación oficial de tu distribución.'; exit 1; }
docker info >/dev/null
python3 -m venv .venv-updater
.venv-updater/bin/python -m pip install -r requirements.updater.lock
echo 'Preparado. Usa updater.transfer stage-linux con el respaldo y la clave transferidos por separado.'
echo 'No se han arrancado aplicaciones públicas ni se han importado bases de datos.'
