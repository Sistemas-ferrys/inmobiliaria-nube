"""Approvals, community rules, daily schedules and explicitly manual execution."""
import hashlib,json,secrets,os
from datetime import datetime,timedelta
from pathlib import Path
from urllib.parse import urlsplit
from .core import now,MADRID
from .community_api import check,publish,telegram,read_discord,CommunityError

SEEDS=[('Oportunidades tristan','whatsapp','manual','España'),('Inv. Inmobiliarias ESPAÑA','whatsapp','manual','España'),('Zona3 Cádiz','whatsapp','campus_link','Cádiz'),('Zona3 Andalucía','whatsapp','campus_link','Andalucía'),('Zona3 Málaga','whatsapp','campus_link','Málaga'),('InversionNpl.com I-IV','whatsapp','excluded',''),('Comunidad Zona3','whatsapp','read_only',''),('Tristan el subastero general','whatsapp','read_only',''),('SEVILLA/MÁLAGA/CÁDIZ IN.','whatsapp','excluded',''),('Grupos personales','whatsapp','excluded',''),('Grupos de formación','whatsapp','excluded',''),('El Enjambre #compra-venta','discord','manual','España'),('Zona3.club pendiente de verificar','discord','excluded',''),('Campus Zona3','campus','manual','España'),('LinkedIn privado','linkedin','manual','España')]

def decode(r):return dict(r) if r else None

class Diffusion:
    def __init__(self,store):self.s=store
    def seed(self,company):
        with self.s.db() as c:
            for name,kind,mode,zone in SEEDS:
                key=hashlib.sha256(f'{company}:{name}'.encode()).hexdigest()
                cfg={'zones':[zone] if zone else [],'rules':'Verificar normas y permiso de la comunidad antes de activar','permission_confirmed':False}
                c.execute('INSERT OR IGNORE INTO channels(id,company,name,kind,mode,config) VALUES(?,?,?,?,?,?)',(key,company,name,kind,mode,json.dumps(cfg,ensure_ascii=False)))
    def channel(self,d):
        if d['kind'] not in ('whatsapp','linkedin','discord','telegram','campus','external'):raise ValueError('Canal no reconocido')
        if d['mode'] not in ('manual','campus_link','api','read_only','excluded'):raise ValueError('Modalidad inválida')
        if d['mode']=='api' and d['kind'] not in ('discord','telegram'):raise ValueError('Ese canal solo admite ejecución manual asistida')
        cfg=d.get('config',{})
        allowed={'external_id','token_env','zones','rules','permission_confirmed','publication_url','campus_host','enabled','read_enabled','api_read_from'}
        if set(cfg)-allowed:raise ValueError('Configuración de canal no permitida; las claves se guardan en la bóveda')
        if cfg.get('api_read_from'):
            stamp=datetime.fromisoformat(cfg['api_read_from'])
            if stamp.tzinfo is None:raise ValueError('Fecha de lectura sin zona')
        identifier=d.get('id') or secrets.token_hex(16)
        with self.s.db() as c:
            prior=c.execute('SELECT company FROM channels WHERE id=?',(identifier,)).fetchone()
            if prior and prior['company']!=int(d['company']):raise ValueError('No cambiar compañía del canal')
            c.execute("INSERT INTO channels(id,company,name,kind,mode,config) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,kind=excluded.kind,mode=excluded.mode,config=excluded.config,state='pending_configuration'",(identifier,int(d['company']),str(d['name'])[:150],d['kind'],d['mode'],json.dumps(cfg,ensure_ascii=False)))
            c.execute("UPDATE publications SET state='draft',approved_hash=NULL,approved_by=NULL WHERE channel=? AND state IN ('approved','scheduled','pending_approval')",(identifier,))
        return {'id':identifier}
    def channel_check(self,identifier):
        with self.s.db() as c:r=c.execute('SELECT * FROM channels WHERE id=?',(identifier,)).fetchone()
        if not r:raise ValueError('Canal no encontrado')
        result=check(dict(r))
        with self.s.db() as c:c.execute('UPDATE channels SET state=?,last_checked=? WHERE id=?',(result['state'],now().isoformat(),identifier))
        return result
    def save(self,d,actor):
        identifier=d.get('id') or secrets.token_hex(16);due=datetime.fromisoformat(d.get('due') or now().isoformat())
        if due.tzinfo is None:raise ValueError('Hora con zona obligatoria')
        with self.s.db() as c:
            asset=c.execute('SELECT * FROM assets WHERE id=? AND company=?',(d['asset'],int(d['company']))).fetchone();channel=c.execute('SELECT * FROM channels WHERE id=? AND company=?',(d['channel'],int(d['company']))).fetchone()
            if not asset or not channel:raise ValueError('Activo/canal no pertenece a compañía')
            if channel['mode'] in ('excluded','read_only'):raise ValueError('Grupo excluido o solo lectura')
            if d.get('document') and not c.execute("SELECT 1 FROM documents WHERE id=? AND company=? AND state='approved'",(d['document'],d['company'])).fetchone():raise ValueError('Revisa y aprueba el documento antes de adjuntarlo')
            cfg=d.get('config',{});cfg={k:v for k,v in cfg.items() if k in ('campus_url','reply_to','source_message','geography_confirmed','rules_confirmed','image')};cfg['asset_version']=asset['version']
            if cfg.get('image'):
                from .connections import config
                from urllib.parse import urlsplit
                url=str(cfg['image'].get('url',''))
                if d.get('document') or cfg['image'].get('type')!='image' or not url.startswith(config()['public_url'].rstrip('/')+'/media/') or '/' in urlsplit(url).path.rsplit('/',1)[-1]:raise ValueError('Selecciona una imagen propia o un PDF, no ambos')
            prior=c.execute('SELECT state,company FROM publications WHERE id=?',(identifier,)).fetchone()
            if prior and (prior['company']!=int(d['company']) or prior['state'] in ('sending','executed','manual_done','uncertain')):raise ValueError('Publicación ya ejecutada/en curso o de otra compañía')
            if not str(d['text']).strip() or len(d['text'])>6000:raise ValueError('Texto no válido')
            c.execute("INSERT INTO publications(id,company,asset,channel,kind,text,document,config,state,due,created) VALUES(?,?,?,?,?,?,?,?,'draft',?,?) ON CONFLICT(id) DO UPDATE SET asset=excluded.asset,channel=excluded.channel,kind=excluded.kind,text=excluded.text,document=excluded.document,config=excluded.config,state='draft',due=excluded.due,approved_hash=NULL,approved_by=NULL,approved_at=NULL",(identifier,int(d['company']),d['asset'],d['channel'],d.get('kind','publication'),d['text'],d.get('document'),json.dumps(cfg,ensure_ascii=False),due.isoformat(),now().isoformat()))
            self.s.audit(c,'publication_saved',{'id':identifier,'actor':actor})
        return {'id':identifier}
    def record(self,identifier):
        with self.s.db() as c:
            r=c.execute('SELECT * FROM publications WHERE id=?',(identifier,)).fetchone()
            if not r:raise ValueError('Publicación no encontrada')
            asset=c.execute('SELECT * FROM assets WHERE id=?',(r['asset'],)).fetchone();channel=c.execute('SELECT * FROM channels WHERE id=?',(r['channel'],)).fetchone()
            doc=c.execute('SELECT sha256,state FROM documents WHERE id=?',(r['document'],)).fetchone() if r['document'] else None
        return dict(r),dict(asset),dict(channel),dict(doc) if doc else None
    def digest(self,r,a,ch,doc):
        return hashlib.sha256(json.dumps([r['company'],r['asset'],a['version'],a['state'],r['channel'],ch['mode'],ch['config'],r['kind'],r['text'],r['document'],doc,r['config'],r['due']],sort_keys=True).encode()).hexdigest()
    def validate(self,r,a,ch,doc):
        cfg=json.loads(r['config']);channel=json.loads(ch['config'])
        if ch['mode'] in ('excluded','read_only') or channel.get('permission_confirmed') is not True:raise ValueError('Falta autorización del canal')
        if not cfg.get('geography_confirmed') or not cfg.get('rules_confirmed'):raise ValueError('Confirma zona geográfica y normas del grupo')
        if a['state']!='approved' or cfg.get('asset_version')!=a['version']:raise ValueError('Activo actualizado o sin validar; revisar de nuevo')
        if r['document'] and (not doc or doc['state']!='approved'):raise ValueError('Documento sin validar')
        if ch['mode']=='campus_link':
            url=cfg.get('campus_url','');p=urlsplit(url);host=channel.get('campus_host','')
            if not host or p.scheme!='https' or p.hostname!=host or url.strip()!=r['text'].strip() or r['document']:raise ValueError('Zona3: comparte solo el enlace del Campus autorizado, sin adjuntos ni texto de oferta')
        if r['kind']=='reply':return
        day=datetime.fromisoformat(r['due']).astimezone(MADRID).date().isoformat()
        cutoff=(datetime.fromisoformat(r['due']).astimezone(MADRID).date()-timedelta(days=14)).isoformat()
        with self.s.db() as c:
            taken=c.execute('SELECT publication FROM publication_days WHERE company=? AND channel=? AND day=?',(r['company'],r['channel'],day)).fetchone()
            if taken and taken['publication']!=r['id']:raise ValueError('Ya hay una publicación en este grupo para ese día')
            rows=c.execute("SELECT id,due FROM publications WHERE company=? AND channel=? AND asset=? AND state IN ('executed','manual_done','uncertain','sending')",(r['company'],r['channel'],r['asset'])).fetchall()
        for row in rows:
            if row['id']!=r['id'] and datetime.fromisoformat(row['due']).astimezone(MADRID).date().isoformat()>cutoff:raise ValueError('Este activo ya se difundió en el grupo hace menos de 14 días')
    def approve(self,identifier,actor,role):
        if role not in ('admin','approver'):raise PermissionError('Requiere aprobador')
        required=self.s.setting('diffusion_approver_id')
        if not required or actor!=required:raise PermissionError('Debe aprobar Armando mediante su usuario configurado')
        r,a,ch,doc=self.record(identifier)
        if r['state'] not in ('draft','pending_approval','failed'):raise ValueError('Estado no aprobable')
        self.validate(r,a,ch,doc);digest=self.digest(r,a,ch,doc)
        with self.s.db() as c:
            c.execute("UPDATE publications SET state='approved',approved_hash=?,approved_by=?,approved_at=? WHERE id=?",(digest,actor,now().isoformat(),identifier))
            c.execute('INSERT INTO approval_history VALUES(?,?,?,?,?,?,?)',(identifier+':'+now().isoformat(),r['company'],'publication',identifier,actor,now().isoformat(),json.dumps({'publication':r,'channel':ch,'document':doc,'hash':digest},ensure_ascii=False)))
            self.s.audit(c,'publication_approved',{'id':identifier,'actor':actor,'hash':digest,'destination':r['channel'],'text':r['text'],'document':r['document']})
    def execute(self,identifier,manual=False,evidence=''):
        r,a,ch,doc=self.record(identifier)
        if r['state']!='approved' or r['approved_hash']!=self.digest(r,a,ch,doc):raise ValueError('Aprobación ausente o invalidada')
        self.validate(r,a,ch,doc)
        if datetime.fromisoformat(r['due'])>now():raise ValueError('Todavía no es la hora programada')
        if datetime.fromisoformat(r['due']).astimezone(MADRID).date()!=now().astimezone(MADRID).date():raise ValueError('Fecha vencida: reprogramar y aprobar para no cambiar el día autorizado')
        if manual and ch['mode']=='api':raise ValueError('No confundir confirmación manual con envío API')
        if not manual and ch['mode']!='api':return {'state':'manual_pending','text':r['text'],'document':r['document']}
        if not manual and os.getenv('SEND_ENABLED','false')!='true':raise ValueError('Envíos desactivados en servidor')
        if manual and not evidence.strip():raise ValueError('Indica evidencia o confirmación de la publicación real')
        with self.s.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("UPDATE publications SET state='sending' WHERE id=? AND state='approved'",(identifier,)).rowcount:return {'state':'busy'}
            if r['kind']!='reply':
                day=now().astimezone(MADRID).date().isoformat()
                inserted=c.execute('INSERT OR IGNORE INTO publication_days VALUES(?,?,?,?)',(r['company'],r['channel'],day,identifier)).rowcount
                existing=c.execute('SELECT publication FROM publication_days WHERE company=? AND channel=? AND day=?',(r['company'],r['channel'],day)).fetchone()
                if not inserted and existing['publication']!=identifier:
                    c.execute("UPDATE publications SET state='approved' WHERE id=?",(identifier,));raise ValueError('Publicación del día ya reservada')
        try:
            if manual:remote=evidence[:500];state='manual_done'
            else:
                document=None
                if r['document']:
                    path=Path(os.getenv('DATA_DIR','/data'))/'private-docs'/(r['document']+'.pdf')
                    document=('dossier.pdf',path.read_bytes())
                if doc and hashlib.sha256(document[1]).hexdigest()!=doc['sha256']:raise ValueError('Documento modificado; revisar aprobación')
                image=json.loads(r['config']).get('image')
                if image:
                    token=urlsplit(image['url']).path.rsplit('/',1)[-1]
                    if not all(c in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-. ' for c in token):raise ValueError('Imagen no válida')
                    path=Path(os.getenv('DATA_DIR','/data'))/'media'/token;raw=path.read_bytes()
                    mime='image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else ''
                    if not mime or len(raw)>7000000:raise ValueError('Imagen no válida')
                    document=(path.name,raw,mime)
                remote=publish(ch,r,document);state='executed'
            with self.s.db() as c:
                c.execute('UPDATE publications SET state=?,remote_id=? WHERE id=?',(state,remote,identifier));self.s.audit(c,'publication_result',{'id':identifier,'mode':'manual' if manual else 'api','provider_id':remote})
            return {'state':state,'remote_id':remote}
        except CommunityError as e:
            # A 4xx rejection is definite, except provider rate limit. No blind POST retry.
            state='failed' if e.status<500 else 'uncertain'
            with self.s.db() as c:c.execute('UPDATE publications SET state=? WHERE id=?',(state,identifier))
            self.s.incident('publication:'+identifier,'technical',str(e));raise
        except Exception:
            with self.s.db() as c:c.execute("UPDATE publications SET state='uncertain' WHERE id=?",(identifier,))
            self.s.incident('publication:'+identifier,'technical','Resultado de publicación no confirmado: revisar antes de repetir');raise
    def daily(self,companies):
        clock=now().astimezone(MADRID)
        for company in companies:
            for name,hour,minute in [('morning',8,50),('afternoon',14,50)]:
                if (clock.hour,clock.minute)<(hour,minute):continue
                key=f'diffusion:{company}:{clock.date()}:{name}'
                detail='Revisar respuestas y elegir activo del día; generar borrador y solicitar autorización de Armando.' if name=='morning' else 'Revisar respuestas pendientes y preparar borradores para aprobación.'
                with self.s.db() as c:
                    c.execute("INSERT OR IGNORE INTO scheduled_runs VALUES(?,?,'pending',?)",(key,now().isoformat(),json.dumps({'company':company,'detail':detail},ensure_ascii=False)))
            self.seed(company)
    def receive(self,channel,message):
        with self.s.db() as c:
            key=channel['id']+':'+str(message['id'])
            c.execute('INSERT OR IGNORE INTO community_messages(id,company,channel,remote_id,author,text,created) VALUES(?,?,?,?,?,?,?)',(key,channel['company'],channel['id'],str(message['id']),str(message.get('author',''))[:200],str(message.get('text',''))[:6000],message.get('created',now().isoformat())))
    def poll(self):
        with self.s.db() as c:channels=[dict(r) for r in c.execute("SELECT * FROM channels WHERE mode='api'")]
        telegram_tokens={}
        for ch in channels:
            cfg=json.loads(ch['config'])
            if not cfg.get('enabled') or not cfg.get('read_enabled') or not cfg.get('api_read_from'):continue
            try:
                start=datetime.fromisoformat(cfg['api_read_from']);check(ch)
                if ch['kind']=='telegram':telegram_tokens.setdefault(cfg['token_env'],[]).append(ch);continue
                if ch['kind']!='discord':continue
                key='discord:'+ch['id']
                with self.s.db() as c:cursor=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
                # Discord snowflakes encode milliseconds since 2015; do not read historical traffic by default.
                after=cursor['value'] if cursor else str(max(0,int((start.timestamp()*1000-1420070400000)))<<22)
                messages=read_discord(ch,after)
                for m in sorted(messages,key=lambda x:int(x['id'])):
                    if not m.get('author',{}).get('bot'):
                        self.receive(ch,{'id':m['id'],'text':m.get('content',''),'author':m.get('author',{}).get('id',''),'created':m['timestamp']})
                    with self.s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,m['id']))
            except Exception as e:self.s.incident('community-read:'+ch['id'],'technical','Lectura de comunidad pendiente: '+type(e).__name__)
        for token,items in telegram_tokens.items():
            try:
                key='telegram:'+token
                with self.s.db() as c:cursor=c.execute('SELECT value FROM cursors WHERE key=?',(key,)).fetchone()
                updates=telegram('getUpdates',token,{'offset':int(cursor['value']) if cursor else 0,'limit':100,'timeout':0,'allowed_updates':['message','channel_post']})
                for update in updates:
                    m=update.get('message') or update.get('channel_post')
                    if m and not m.get('from',{}).get('is_bot'):
                        for ch in items:
                            cfg=json.loads(ch['config']);external=str(cfg.get('external_id',''))
                            # Require resolved numeric chat ID to prevent cross-chat attribution.
                            if str(m['chat']['id'])==external and datetime.fromtimestamp(m['date'],now().tzinfo)>=datetime.fromisoformat(cfg['api_read_from']):self.receive(ch,{'id':m['message_id'],'text':m.get('text') or m.get('caption',''),'author':str((m.get('from') or m.get('sender_chat') or {}).get('id','')),'created':datetime.fromtimestamp(m['date'],now().tzinfo).isoformat()})
                    with self.s.db() as c:c.execute('INSERT OR REPLACE INTO cursors VALUES(?,?)',(key,str(update['update_id']+1)))
            except Exception as e:self.s.incident('telegram-read:'+token,'technical','Lectura Telegram pendiente: '+type(e).__name__)
    def run(self,companies):
        self.daily(companies)
        with self.s.db() as c:ids=[r['id'] for r in c.execute("SELECT p.id FROM publications p JOIN channels ch ON ch.id=p.channel WHERE p.state='approved' AND ch.mode='api' AND p.due<=? LIMIT 10",(now().isoformat(),))]
        for identifier in ids:
            try:self.execute(identifier)
            except Exception as e:self.s.incident('publication:'+identifier,'technical',str(e)[:250])
