"""Public-key envelopes: the HTTP process never has the private decryption key."""
import base64,json,os,re,secrets
from pathlib import Path
from ..core import now
ALLOWED=re.compile(r'^(?:META_TOKEN_[A-Z0-9_]+|TELEGRAM_(?:BOT_)?TOKEN(?:_[A-Z0-9_]+)?|SMTP_PASSWORD_[A-Z0-9_]+|IMAP_PASSWORD_[A-Z0-9_]+|GEMINI_API_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY|GROQ_API_KEY|ASANA_TOKEN)$')
def keypair(store):
 from cryptography.hazmat.primitives.asymmetric import rsa
 from cryptography.hazmat.primitives import serialization
 root=Path(os.getenv('DATA_DIR','/private'));path=root/'v3-private-key.pem'
 if not path.exists():
  key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
  raw=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
  try:
   fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   with os.fdopen(fd,'wb') as f:f.write(raw)
  except FileExistsError:pass
 key=serialization.load_pem_private_key(path.read_bytes(),password=None)
 pem=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode()
 with store.db() as c:c.execute('INSERT OR REPLACE INTO v3_public_keys VALUES(?,?)',('private-worker',pem))
 return key

def submit(store,company,name,value,actor):
 from cryptography.hazmat.primitives import serialization,hashes
 from cryptography.hazmat.primitives.asymmetric import padding
 if not ALLOWED.fullmatch(name or '') or not isinstance(value,str) or not 1<=len(value.encode())<=12000:raise ValueError('Nombre/tamaño de secreto no permitido')
 with store.db() as c:r=c.execute("SELECT pem FROM v3_public_keys WHERE id='private-worker'").fetchone()
 if not r:raise ValueError('El trabajador privado debe preparar primero su clave pública')
 body=json.dumps({'company':company,'name':name,'value':value},separators=(',',':')).encode()
 from cryptography.hazmat.primitives.ciphers.aead import AESGCM
 key=serialization.load_pem_public_key(r[0].encode());symmetric=AESGCM.generate_key(bit_length=256);nonce=os.urandom(12)
 wrapped=key.encrypt(symmetric,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=b'InmobiliariaV3'))
 encrypted=json.dumps({k:base64.b64encode(v).decode() for k,v in {'key':wrapped,'nonce':nonce,'data':AESGCM(symmetric).encrypt(nonce,body,b'InmobiliariaV3')}.items()}).encode()
 identifier=secrets.token_hex(16)
 with store.db() as c:
  c.execute('INSERT INTO v3_secrets_requests VALUES(?,?,?,?,?,?,?,?)',(identifier,company,name,base64.b64encode(encrypted).decode(),'pending','',actor,now().isoformat()))
  store.audit(c,'v3_secret_queued',{'id':identifier,'company':company,'name':name,'actor':actor})
 return identifier

def consume(store):
 from cryptography.hazmat.primitives import hashes
 from cryptography.hazmat.primitives.asymmetric import padding
 from ..vault import put
 key=keypair(store)
 with store.db() as c:rows=[dict(r) for r in c.execute("SELECT * FROM v3_secrets_requests WHERE state='pending' ORDER BY created LIMIT 5")]
 for r in rows:
  state='done';error=''
  try:
   from cryptography.hazmat.primitives.ciphers.aead import AESGCM
   envelope=json.loads(base64.b64decode(r['ciphertext'],validate=True))
   symmetric=key.decrypt(base64.b64decode(envelope['key'],validate=True),padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=b'InmobiliariaV3'))
   value=json.loads(AESGCM(symmetric).decrypt(base64.b64decode(envelope['nonce'],validate=True),base64.b64decode(envelope['data'],validate=True),b'InmobiliariaV3'))
   if value.get('company')!=r['company'] or value.get('name')!=r['name'] or not ALLOWED.fullmatch(r['name']):raise ValueError('Sobre no coincide')
   if os.getenv(r['name']):raise ValueError('Valor ya definido en configuración conservada; no se sustituye')
   put(r['name'],value['value'])
  except Exception as exc:state='review';error=type(exc).__name__
  with store.db() as c:c.execute('UPDATE v3_secrets_requests SET state=?,error=?,ciphertext=? WHERE id=?',(state,error,'' if state=='done' else r['ciphertext'],r['id']))
