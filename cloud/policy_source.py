"""Load preserved runtime policy, never a build-time secret or example fallback."""
import json,os
from pathlib import Path
def load_policy():
 p=Path(os.environ.get('MIGRATION_POLICY_FILE') or Path(__file__).resolve().parent.parent/'migration-policy.json')
 if p.name.endswith('.example') or not p.is_file():raise ValueError('Falta política privada conservada; configura MIGRATION_POLICY_FILE')
 value=json.loads(p.read_text(encoding='utf-8-sig'))
 if not isinstance(value,dict) or not value:raise ValueError('Política inválida; no se sustituye por una plantilla')
 return value
