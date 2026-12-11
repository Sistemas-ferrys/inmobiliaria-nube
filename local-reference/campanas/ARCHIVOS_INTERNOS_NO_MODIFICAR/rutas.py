import json
import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _data_dir():
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "PatrimonioPlus" / "CampanasCorreo"
    return BASE_DIR / "DATOS_USUARIO"


DATA_DIR = _data_dir()
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _seed(nombre, default_text):
    destino = DATA_DIR / nombre
    if not destino.exists():
        origen = BASE_DIR / nombre
        try:
            if origen.exists():
                shutil.copy2(origen, destino)
            else:
                destino.write_text(default_text, encoding="utf-8")
        except Exception:
            # Último recurso: usar el fichero junto a la aplicación si el perfil
            # local de Windows no fuese escribible por una política corporativa.
            return origen
    return destino


CONFIG_PATH = _seed("configuracion_remitentes.json", '{"remitentes": []}\n')
SYSTEM_CONFIG_PATH = _seed("configuracion_sistema.json", '{}\n')
STATE_PATH = _seed("seguimiento_estado.json", '{"uids": {}}\n')


def leer_json(path, default):
    try:
        value=json.loads(Path(path).read_text(encoding="utf-8"))
        if Path(path)==Path(SYSTEM_CONFIG_PATH):
            # Ignore old hosted endpoints; credentials are loaded from the root .env.
            value={**value,'tracking_url':'local://odoo','monitor_secret':'local'}
        return value
    except Exception:
        if Path(path)==Path(SYSTEM_CONFIG_PATH):return {'tracking_url':'local://odoo','monitor_secret':'local'}
        return default


def escribir_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

