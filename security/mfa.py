"""Persistent TOTP challenges, anti-replay, encrypted seeds, single-use recovery.
All identities and password bindings are provided by the existing authenticated
application; the browser cannot select a user or an audience. RFC 6238 via PyOTP.
"""
import hashlib,hmac,re,secrets,time
from contextlib import contextmanager
from pathlib import Path
from cryptography.fernet import Fernet
import pyotp
TABLES=frozenset(('security_mfa_factors','security_mfa_challenges','security_mfa_recovery','security_mfa_limits','security_mfa_sessions'))
def digest(value):return hashlib.sha256(value.encode()).hexdigest()
def migrate(c):
 for sql in Path(__file__).with_name('schema.sql').read_text().split(';'):
  if sql.strip():c.execute(sql)
class MFA:
 def __init__(self,db,audience,key,postgres=False,clock=None):
  if audience not in ('commercial','employee','admin'):raise ValueError('Audiencia MFA inválida')
  self.db=db;self.audience=audience;self.cipher=Fernet(key.encode());self.postgres=postgres;self.clock=clock or time.time
 @contextmanager
 def tx(self):
  with self.db() as c:
   c.execute('SELECT pg_advisory_xact_lock(90119001)' if self.postgres else 'BEGIN IMMEDIATE')
   yield c
 def begin(self,uid,binding):
  t=int(self.clock());token=secrets.token_hex(32)
  with self.tx() as c:
   limit=c.execute('SELECT * FROM security_mfa_limits WHERE user_id=? AND audience=?',(uid,self.audience)).fetchone()
   if limit and limit['until_at']>t and limit['count']>=15:raise PermissionError('Demasiados intentos MFA; espera 15 minutos')
   f=c.execute('SELECT * FROM security_mfa_factors WHERE user_id=? AND audience=?',(uid,self.audience)).fetchone()
   if not f:
    seed=pyotp.random_base32();version=secrets.token_hex(16)
    c.execute('INSERT INTO security_mfa_factors VALUES(?,?,?,0,-1,?)',(uid,self.audience,self.cipher.encrypt(seed.encode()).decode(),version))
   else:version=f['version']
   c.execute('DELETE FROM security_mfa_challenges WHERE expires<?',(t-3600,))
   c.execute('INSERT INTO security_mfa_challenges(id,user_id,audience,binding,factor_version,expires) VALUES(?,?,?,?,?,?)',(digest(token),uid,self.audience,binding,version,t+300))
  return token
 def _load(self,c,token,binding):
  if not isinstance(token,str) or not re.fullmatch('[a-f0-9]{64}',token):return None,None
  row=c.execute('SELECT * FROM security_mfa_challenges WHERE id=? AND audience=?',(digest(token),self.audience)).fetchone()
  if not row or row['used'] or row['attempts']>=5 or row['expires']<=self.clock():return None,None
  current=binding(row['user_id'])
  if not current or not hmac.compare_digest(row['binding'],current):return None,None
  factor=c.execute('SELECT * FROM security_mfa_factors WHERE user_id=? AND audience=?',(row['user_id'],self.audience)).fetchone()
  if not factor or factor['version']!=row['factor_version']:return None,None
  return row,factor
 def status(self,token,binding,label):
  with self.db() as c:r,f=self._load(c,token,binding)
  if not r:raise PermissionError('Verificación caducada; inicia sesión otra vez')
  result={'required':True,'enrollment':not bool(f['enabled'])}
  if not f['enabled']:
   seed=self.cipher.decrypt(f['secret_enc'].encode()).decode();result.update(secret=seed,uri=pyotp.TOTP(seed).provisioning_uri(name=label(r['user_id'])+' · '+self.audience,issuer_name='Patrimonio Plus'))
  return result
 def confirm(self,token,code,binding,recovery=None):
  t=int(self.clock());failure={'ok':False,'error':'Código incorrecto, utilizado o verificación caducada'}
  with self.tx() as c:
   r,f=self._load(c,token,binding)
   if not r:return failure
   limit=c.execute('SELECT * FROM security_mfa_limits WHERE user_id=? AND audience=?',(r['user_id'],self.audience)).fetchone()
   if limit and limit['until_at']>t and limit['count']>=15:return failure
   count=limit['count']+1 if limit and limit['until_at']>t else 1
   c.execute('INSERT INTO security_mfa_limits VALUES(?,?,?,?) ON CONFLICT(user_id,audience) DO UPDATE SET count=excluded.count,until_at=excluded.until_at',(r['user_id'],self.audience,count,limit['until_at'] if limit and limit['until_at']>t else t+900))
   c.execute('UPDATE security_mfa_challenges SET attempts=attempts+1 WHERE id=?',(r['id'],))
   counter=None;valid=False
   if recovery and f['enabled'] and isinstance(recovery,str) and len(recovery)<=100:
    value=digest(r['user_id']+'|'+self.audience+'|'+recovery.strip())
    valid=bool(c.execute('UPDATE security_mfa_recovery SET used=1 WHERE user_id=? AND audience=? AND digest=? AND used=0',(r['user_id'],self.audience,value)).rowcount)
   elif isinstance(code,str) and re.fullmatch(r'\d{6}',code):
    seed=self.cipher.decrypt(f['secret_enc'].encode()).decode();totp=pyotp.TOTP(seed)
    for step in (t//30,t//30-1,t//30+1):
     if step>f['last_counter'] and hmac.compare_digest(totp.at(step*30),code):counter=step;valid=True;break
   if not valid:return failure
   version=f['version'];codes=[]
   if not f['enabled']:
    version=secrets.token_hex(16);codes=[secrets.token_hex(16) for _ in range(8)]
    c.execute('DELETE FROM security_mfa_recovery WHERE user_id=? AND audience=?',(r['user_id'],self.audience))
    for value in codes:c.execute('INSERT INTO security_mfa_recovery VALUES(?,?,?,0)',(r['user_id'],self.audience,digest(r['user_id']+'|'+self.audience+'|'+value)))
   c.execute('UPDATE security_mfa_factors SET enabled=1,last_counter=?,version=? WHERE user_id=? AND audience=?',(counter if counter is not None else f['last_counter'],version,r['user_id'],self.audience))
   c.execute('UPDATE security_mfa_challenges SET used=1 WHERE id=?',(r['id'],))
   c.execute('DELETE FROM security_mfa_limits WHERE user_id=? AND audience=?',(r['user_id'],self.audience))
   return {'ok':True,'user_id':r['user_id'],'version':version,'binding':r['binding'],'recovery_codes':codes}
 def valid_session(self,uid,version):
  if not isinstance(version,str) or not version:return False
  with self.db() as c:r=c.execute('SELECT version FROM security_mfa_factors WHERE user_id=? AND audience=? AND enabled=1',(uid,self.audience)).fetchone()
  return bool(r and hmac.compare_digest(r['version'],version))
