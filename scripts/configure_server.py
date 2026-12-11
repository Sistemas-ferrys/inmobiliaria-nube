"""Create initial private files once, without printing their secrets."""
import base64,json,os,secrets
from pathlib import Path
root=Path(__file__).resolve().parent.parent
path=root/'.env'
if path.exists():raise SystemExit('.env ya existe. Se conserva; edítalo sin regenerar claves de cifrado.')
text=(root/'.env.example').read_text()
values={'PANEL_PASSWORD':secrets.token_urlsafe(28),'SESSION_SECRET':secrets.token_urlsafe(40),'INTEGRATION_MASTER_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),'BACKUP_KEY':base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),'POSTGRES_PASSWORD':secrets.token_hex(24),'BOT_ADMIN_SECRET':secrets.token_urlsafe(36),'META_VERIFY_TOKEN':secrets.token_urlsafe(32)}
for name,value in values.items():text=text.replace(name+'=\n',name+'='+value+'\n')
path.write_text(text);path.chmod(0o600)
connections=root/'connections.json'
if not connections.exists():connections.write_text((root/'connections.json.example').read_text());connections.chmod(0o600)
print('Creado .env privado con claves aleatorias y connections.json. Rellena dominio/cuentas antes de arrancar. La contraseña de acceso está en PANEL_PASSWORD dentro de .env.')
