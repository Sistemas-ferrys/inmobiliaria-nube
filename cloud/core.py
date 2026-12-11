"""Núcleo persistente. Los envíos se realizan exclusivamente en el worker autorizado."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

MADRID = ZoneInfo('Europe/Madrid')
UTC = timezone.utc


def now():
    return datetime.now(UTC)


def phone(value):
    value = re.sub(r'[\s().-]', '', str(value or ''))
    if value.startswith('00'): value = '+' + value[2:]
    if re.fullmatch(r'[67]\d{8}', value): value = '+34' + value
    if not re.fullmatch(r'\+[1-9]\d{7,14}', value):
        raise ValueError('Teléfono sin prefijo internacional válido')
    return value


class Text(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'): self.skip += 1
        if tag in ('br', 'p', 'div', 'tr'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script', 'style'): self.skip = max(0, self.skip-1)
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


def parse_eml(raw):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    part = message.get_body(preferencelist=('plain', 'html'))
    text = part.get_content() if part else ''
    if part and part.get_content_type() == 'text/html':
        parser = Text(); parser.feed(text); text = ''.join(parser.parts)
    text = re.sub(r'[\u2000-\u200f\xa0]', ' ', text)
    text = re.sub(r'[ \t]+', ' ', text)
    subject = str(message.get('Subject', ''))
    sender = parseaddr(str(message.get('From', '')))[1].lower()
    # Classification is not sender authentication. Production Gmail adapter must
    # validate Authentication-Results and the approved forwarding path first.
    portal = 'idealista' if sender.endswith('@idealista.com') else 'fotocasa' if sender.endswith('@fotocasa.pro') else 'desconocido'
    origin = 'milanuncios' if portal == 'fotocasa' and 'milanuncios' in (subject+text).lower() else portal
    ref = re.search(r'(?:Referencia\s*:|Ref\s*[.:]|con ref\s*:)\s*([\w-]+)', text+'\n'+subject, re.I)
    reply = parseaddr(str(message.get('Reply-To', '')))[1].lower()
    excluded_domains=('idealista.com','idealista.es','fotocasa.pro','fotocasa.es','habitaclia.com','milanuncios.com','adevinta.com')
    def customer_email(value):
        domain=value.split('@')[-1]
        return bool(re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value)) and not any(domain==d or domain.endswith('.'+d) for d in excluded_domains)
    email = reply if customer_email(reply) else ''
    if not email:
        addresses=re.findall(r'(?:e-?mail|correo(?: electrónico)?)[ :]+([\w.+-]+@[\w.-]+\.[a-z]{2,})',text,re.I)
        addresses=list(dict.fromkeys(v.lower() for v in addresses if customer_email(v.lower())))
        if len(addresses)==1:email=addresses[0]
    # Only labeled customer phones or standalone header lines. Footer/helpdesk
    # numbers, ambiguous matches and unlabelled text go to human review.
    candidates=[]
    for line in text.splitlines()[:40]:
        if re.search(r'ayuda|soporte|atención al cliente|politica de privacidad|política de privacidad|no respondas',line,re.I):break
        matched=re.search(r'(?:teléfono|telefono|móvil|movil|whatsapp|phone)[ :]+([+\d][\d ()-]{6,24}\d)',line,re.I) or re.fullmatch(r'\s*([+\d][\d ()-]{6,24}\d)\s*',line)
        if matched:
            try:candidates.append(phone(matched.group(1)))
            except ValueError:pass
    candidates=list(dict.fromkeys(candidates));customer_phone=candidates[0] if len(candidates)==1 else ''
    name_match=re.search(r'(?:nombre(?: completo)?)[ :]+([^\n]{2,150})',text,re.I)
    customer_name=name_match.group(1).strip() if name_match else (parseaddr(str(message.get('Reply-To','')))[0].strip()[:150] if email else '')
    return {'id': str(message.get('Message-ID') or hashlib.sha256(raw).hexdigest()),
            'portal': portal, 'origin': origin, 'reference': ref.group(1) if ref else '',
            'email': email, 'phone': customer_phone, 'text': text.strip(),
            'subject': subject, 'date': str(message.get('Date', '')),
            'suggested_channel': 'whatsapp' if customer_phone else 'email' if email else 'review',
            'authentication_verified': False, 'name':customer_name}


class Store:
    def __init__(self, path):
        self.path = str(path)
        # Runtime roles cannot own/migrate the schema. A one-shot owner migrates
        # before services start; tests/legacy retain their isolated initialization.
        if os.getenv('APP_SCHEMA_MANAGED')=='true':return
        with self.db() as c:
            c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS attempts(key TEXT PRIMARY KEY,count INTEGER NOT NULL,next_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS senders(id TEXT PRIMARY KEY,channel TEXT NOT NULL,label TEXT NOT NULL,company INTEGER NOT NULL,external_id TEXT NOT NULL,profile TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS threads(id TEXT PRIMARY KEY,sender TEXT NOT NULL,destination TEXT NOT NULL,company INTEGER NOT NULL,control TEXT NOT NULL DEFAULT 'manual',optout INTEGER NOT NULL DEFAULT 0,UNIQUE(sender,destination,company));
            CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,thread TEXT NOT NULL,kind TEXT NOT NULL,payload TEXT NOT NULL,state TEXT NOT NULL,created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY,kind TEXT NOT NULL,detail TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending');
            CREATE TABLE IF NOT EXISTS campaigns(id TEXT PRIMARY KEY,name TEXT NOT NULL,sender TEXT NOT NULL,company INTEGER NOT NULL,due TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'draft',content TEXT NOT NULL,approved_at TEXT);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,campaign TEXT NOT NULL,channel TEXT NOT NULL,destination TEXT NOT NULL,state TEXT NOT NULL DEFAULT 'pending',detail TEXT,UNIQUE(campaign,channel,destination));
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,created TEXT NOT NULL,action TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS outbound(id TEXT PRIMARY KEY,kind TEXT NOT NULL,source TEXT NOT NULL,sender TEXT NOT NULL,destination TEXT NOT NULL,text TEXT NOT NULL,content TEXT NOT NULL,state TEXT NOT NULL,provider_id TEXT,engine_id TEXT,company INTEGER NOT NULL,person TEXT NOT NULL,created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS appointments(id TEXT PRIMARY KEY,property_id INTEGER NOT NULL,start TEXT NOT NULL,stop TEXT NOT NULL,state TEXT NOT NULL,detail TEXT NOT NULL);
            ''')
            conflicts=c.execute("SELECT external_id FROM senders WHERE channel='whatsapp' AND enabled=1 GROUP BY external_id HAVING COUNT(*)>1").fetchall()
            if conflicts:raise ValueError('Hay Phone Number IDs activos duplicados: revisa remitentes antes de iniciar; no se ha eliminado ninguno')
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS whatsapp_external_active ON senders(external_id) WHERE channel='whatsapp' AND enabled=1")
    @contextmanager
    def db(self):
        from .database import connect
        with connect(self.path) as c:yield c
    def audit(self, c, action, payload):
        c.execute('INSERT INTO audit(created,action,payload) VALUES(?,?,?)', (now().isoformat(),action,json.dumps(payload,ensure_ascii=False)))
    def setting(self, key, default=None):
        with self.db() as c: r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        return json.loads(r[0]) if r else default
    def configure(self, key, value):
        if not re.fullmatch(r'ai_company:[1-9][0-9]*',key) and key not in ('portal_routes','budget','monthly_day','monthly_notify','policy','ai','private_connections','diffusion_approver_id','send_limits','meta_templates'):
            raise ValueError('Configuración no admitida')
        with self.db() as c:
            c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))
            self.audit(c,'configure',{'key':key})
    def add_sender(self, d):
        if d['channel'] not in ('whatsapp','email','telegram'): raise ValueError('Canal no válido')
        if not str(d['id']).strip() or int(d['company'])<=0: raise ValueError('Falta remitente o compañía')
        if d['channel'] in ('whatsapp','telegram') and not str(d['external_id']).isdigit(): raise ValueError('Se necesita Phone Number ID')
        with self.db() as c:
            if d['channel']=='telegram' and d.get('enabled',False) and c.execute("SELECT 1 FROM senders WHERE channel='telegram' AND enabled=1 AND external_id=? AND id<>?",(d['external_id'],d['id'])).fetchone():raise ValueError('Bot activo ya asignado a otra identidad')
            if d['channel']=='whatsapp' and d.get('enabled',False) and c.execute("SELECT 1 FROM senders WHERE channel='whatsapp' AND enabled=1 AND external_id=? AND id<>?",(d['external_id'],d['id'])).fetchone():raise ValueError('El Phone Number ID ya pertenece a otro remitente activo; no se permite un mapeo ambiguo entre empresas')
            existing=c.execute('SELECT * FROM senders WHERE id=?',(d['id'],)).fetchone()
            if existing and (existing['company']!=int(d['company']) or existing['external_id']!=d['external_id'] or existing['channel']!=d['channel']):
                raise ValueError('Crea otro remitente para cambiar identidad o compañía; preservar conversaciones existentes')
            c.execute('INSERT INTO senders VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,profile=excluded.profile,enabled=excluded.enabled',
                      (d['id'],d['channel'],d['label'],int(d['company']),d['external_id'],d.get('profile',''),int(bool(d.get('enabled',False)))))
            self.audit(c,'sender',{'id':d['id']})
    def thread(self, sender, destination):
        with self.db() as c:
            s=c.execute('SELECT * FROM senders WHERE id=?',(sender,)).fetchone()
            if not s or not s['enabled']: raise ValueError('Remitente no habilitado')
            destination=phone(destination) if s['channel']=='whatsapp' else destination.strip().lower()
            if s['channel']=='telegram' and not re.fullmatch(r'[1-9][0-9]{0,18}',destination):raise ValueError('Chat privado Telegram inválido')
            if s['channel']=='email' and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',destination): raise ValueError('Correo inválido')
            key=hashlib.sha256(f'{sender}|{destination}|{s["company"]}'.encode()).hexdigest()
            c.execute('INSERT OR IGNORE INTO threads(id,sender,destination,company) VALUES(?,?,?,?)',(key,sender,destination,s['company']))
        return key
    def control(self, thread, control):
        if control not in ('automatic','human','paused','manual'): raise ValueError('Control no válido')
        with self.db() as c:
            r=c.execute('SELECT * FROM threads WHERE id=?',(thread,)).fetchone()
            if not r: raise ValueError('Conversación no encontrada')
            if r['optout'] and control=='automatic': raise ValueError('No reactivar una baja')
            c.execute('UPDATE threads SET control=? WHERE id=?',(control,thread));self.audit(c,'control',{'thread':thread,'control':control})
            if control=='automatic':
                c.execute("UPDATE events SET state='queued' WHERE id=(SELECT id FROM events WHERE thread=? AND kind='text' AND state IN ('manual','review') ORDER BY created DESC LIMIT 1)",(thread,))
                c.execute("DELETE FROM attempts WHERE key IN (SELECT id FROM events WHERE thread=? AND state='queued')",(thread,))
    def incident(self, key, kind, detail):
        with self.db() as c:c.execute('INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,?,?)',(key,kind,detail))
    def ingest(self, sender, destination, identifier, kind, payload):
        thread=self.thread(sender,destination)
        identifier=sender+':'+identifier
        with self.db() as c:
            r=c.execute('SELECT * FROM threads WHERE id=?',(thread,)).fetchone()
            state='queued' if r['control']=='automatic' and not r['optout'] else 'manual'
            if kind!='text':state='review'
            inserted=c.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)',(identifier,thread,kind,json.dumps(payload,ensure_ascii=False),state,now().isoformat())).rowcount
            if inserted:self.audit(c,'event_received',{'schema_version':'v1','event_id':identifier,'correlation_id':thread,'tenant_company_id':r['company'],'actor_type':'service','actor_id':'channel-ingress','classification':'CONFIDENTIAL','kind':kind})
        if inserted and kind!='text':self.incident(identifier,'commercial','Archivo o audio recibido; revisar en el canal original. Sin respuesta automática.')
        body=payload.get('text',{}) if isinstance(payload,dict) else {}
        text=body.get('body','') if isinstance(body,dict) else str(body)
        if inserted and not getattr(self,'service_mode',False) and kind=='text' and text.strip().casefold() in ('stop','baja','no me contactes','no me escribas más','unsubscribe'):
            self.stop(thread)
            with self.db() as c:c.execute("UPDATE events SET state='done' WHERE id=?",(identifier,))
            state='done'
        from .deployment import cloud_role
        if inserted and not cloud_role() and getattr(self,'service_mode',False) and kind=='text' and state=='manual':
            from .permissions import Permissions,reject
            if reject(text):
                Permissions(self).consume({'id':identifier},dict(r),text)
                with self.db() as c:c.execute("UPDATE events SET state='done' WHERE id=?",(identifier,))
                state='done'
        return {'inserted':bool(inserted),'thread':thread,'state':state}
    def stop(self, thread):
        with self.db() as c:
            c.execute("UPDATE threads SET optout=1,control='paused' WHERE id=?",(thread,))
            r=c.execute('SELECT * FROM threads WHERE id=?',(thread,)).fetchone()
            if r:
                channel=c.execute('SELECT channel FROM senders WHERE id=?',(r['sender'],)).fetchone()[0]
                c.execute("UPDATE jobs SET state='cancelled',detail='Baja' WHERE destination=? AND channel=? AND state='pending' AND campaign IN (SELECT id FROM campaigns WHERE company=?)",(r['destination'],channel,r['company']))
            self.audit(c,'optout',{'thread':thread})
    def campaign(self,d, clock=None):
        clock=clock or now();due=datetime.fromisoformat(d['due'])
        if due.tzinfo is None: raise ValueError('Fecha sin zona horaria')
        if due<=clock: raise ValueError('Elegir una fecha futura')
        with self.db() as c:
            s=c.execute('SELECT * FROM senders WHERE id=? AND enabled=1',(d['sender'],)).fetchone()
            if not s or s['company']!=int(d['company']): raise ValueError('Remitente o compañía incorrectos')
            # Explicit channel consent is required in real mode, never inferred from import.
            c.execute('INSERT INTO campaigns(id,name,sender,company,due,content) VALUES(?,?,?,?,?,?)',(d['id'],d['name'],d['sender'],d['company'],due.astimezone(UTC).isoformat(),json.dumps(d.get('content',{}),ensure_ascii=False)))
            batches=d.get('destinations_by_channel') or {s['channel']:d['destinations']}
            routing=d.get('content',{}).get('channel_senders',{})
            for channel,destinations in batches.items():
                selected=routing.get(channel,d['sender'])
                account=c.execute('SELECT * FROM senders WHERE id=? AND enabled=1',(selected,)).fetchone()
                if not account or account['company']!=s['company'] or account['channel']!=channel:raise ValueError('Cuenta del canal no válida para esta empresa')
                for dest in destinations:
                    dest=phone(dest) if channel=='whatsapp' else dest.strip().lower()
                    if channel=='email' and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',dest):raise ValueError('Correo no válido')
                    jid=hashlib.sha256(f'{d["id"]}|{channel}|{dest}'.encode()).hexdigest()
                    c.execute('INSERT OR IGNORE INTO jobs(id,campaign,channel,destination) VALUES(?,?,?,?)',(jid,d['id'],channel,dest))
            self.audit(c,'campaign_created',{'id':d['id']})
    def approve(self, identifier, clock=None):
        clock=clock or now()
        with self.db() as c:
            r=c.execute('SELECT * FROM campaigns WHERE id=?',(identifier,)).fetchone()
            if not r or r['state'] not in ('draft','paused'):raise ValueError('Campaña no aprobable')
            if datetime.fromisoformat(r['due'])<=clock:raise ValueError('Fecha pasada: reprogramar antes de aprobar')
            c.execute("UPDATE campaigns SET state='approved',approved_at=? WHERE id=?",(clock.isoformat(),identifier));self.audit(c,'approve',{'id':identifier})
    def change_campaign(self, identifier, action, due=None):
        if action not in ('pause','cancel','reschedule'):raise ValueError('Acción no admitida')
        with self.db() as c:
            r=c.execute('SELECT * FROM campaigns WHERE id=?',(identifier,)).fetchone()
            if not r or r['state']=='cancelled':raise ValueError('Campaña no editable')
            if action=='reschedule':
                dt=datetime.fromisoformat(due)
                if dt.tzinfo is None or dt<=now():raise ValueError('Fecha futura con zona horaria obligatoria')
                c.execute("UPDATE campaigns SET due=?,state='draft',approved_at=NULL WHERE id=?",(dt.astimezone(UTC).isoformat(),identifier))
            else:
                c.execute('UPDATE campaigns SET state=? WHERE id=?',('paused' if action=='pause' else 'cancelled',identifier))
                if action=='cancel':c.execute("UPDATE jobs SET state='cancelled' WHERE campaign=? AND state='pending'",(identifier,))
            self.audit(c,action,{'id':identifier})
    def tick(self, clock=None):
        """Single atomic claim; in this release deliveries are simulations ONLY."""
        clock=clock or now();budget=self.setting('budget',{'forecast_eur':0,'authorized_eur':100})
        limit=min(float(budget.get('authorized_eur',100)),200)
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            for r in c.execute("SELECT * FROM campaigns WHERE state IN ('draft','approved')").fetchall():
                if datetime.fromisoformat(r['due'])>clock:continue
                if r['state']=='draft':
                    c.execute("UPDATE campaigns SET state='expired' WHERE id=?",(r['id'],));continue
                if float(budget.get('forecast_eur',0))>limit:
                    c.execute("UPDATE campaigns SET state='budget_hold' WHERE id=?",(r['id'],));continue
                c.execute("UPDATE jobs SET state='cancelled',detail='Baja registrada' WHERE campaign=? AND state='pending' AND EXISTS (SELECT 1 FROM threads t JOIN senders s ON s.id=t.sender WHERE t.optout=1 AND t.company=? AND t.destination=jobs.destination AND s.channel=jobs.channel)",(r['id'],r['company']))
                c.execute("UPDATE jobs SET state='simulated',detail='SIMULACIÓN: no se ha enviado' WHERE campaign=? AND state='pending'",(r['id'],))
                c.execute("UPDATE campaigns SET state='simulated' WHERE id=?",(r['id'],))
            local=clock.astimezone(MADRID)
            if local.day>=25:
                year=local.year+(local.month==12); month=local.month%12+1
                key=f'monthly:{year:04d}-{month:02d}'
                c.execute('INSERT OR IGNORE INTO incidents(id,kind,detail) VALUES(?,?,?)',(key,'monthly',f'Preparar propuesta para el día 1 de {month:02d}/{year} a las 10:00 Europe/Madrid; requiere aprobación. Aviso Odoo info@ pendiente de conectar.'))
    def appointment(self,d):
        if d.get('confirmed_by_team') is not True:raise ValueError('El equipo debe confirmar la cita')
        start=datetime.fromisoformat(d['start']);end=datetime.fromisoformat(d['stop'])
        if start.tzinfo is None or end.tzinfo is None or end<=start:raise ValueError('Fechas de cita incorrectas')
        with self.db() as c:
            c.execute('INSERT INTO appointments VALUES(?,?,?,?,?,?)',(d['id'],int(d['property_id']),start.isoformat(),end.isoformat(),'pending_odoo',json.dumps(d,ensure_ascii=False)))
            self.audit(c,'appointment_confirmed',{'id':d['id']})
    def webhook(self, raw, signature, secret):
        expected='sha256='+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
        if not secret or not hmac.compare_digest(expected,signature):raise PermissionError('Firma Meta inválida')
        from .meta_contract import validate
        data=validate(json.loads(raw));out=[]
        for entry in data.get('entry',[]):
            for change in entry.get('changes',[]):
                if change.get('field','messages') not in ('messages','message_echoes'):continue
                value=change.get('value',{});pid=value.get('metadata',{}).get('phone_number_id')
                with self.db() as c:matches=c.execute("SELECT id FROM senders WHERE channel='whatsapp' AND external_id=? AND enabled=1",(pid,)).fetchall()
                if len(matches)>1:raise ValueError('Mapeo WhatsApp ambiguo; no se ha atribuido el evento a ninguna compañía')
                if not matches:raise RuntimeError('Cuenta Meta no configurada; recepción pendiente de reintento')
                s=matches[0]
                for m in value.get('messages',[]):
                    from .deployment import cloud_role
                    if getattr(self,'service_mode',False) and not cloud_role():
                        from .connections import config
                        account=next((x for x in config().get('senders',[]) if x['id']==s['id']),{})
                        key=self.thread(s['id'],phone('+'+m['from'].lstrip('+')))
                        with self.db() as c:thread=c.execute('SELECT * FROM threads WHERE id=?',(key,)).fetchone()
                        if account.get('chatbot_enabled') and thread['control']=='manual' and not thread['optout']:self.control(key,'automatic')
                    if m.get('type')=='text':m={**m,'customer_name':next((x.get('profile',{}).get('name','') for x in value.get('contacts',[]) if x.get('wa_id')==m['from']),'')}
                    out.append(self.ingest(s['id'],phone('+'+m['from'].lstrip('+')),m['id'],m['type'],m))
                for m in value.get('message_echoes',[]):
                    thread=self.thread(s['id'],phone('+'+m['to'].lstrip('+')));self.control(thread,'human')
                # Preserve all status events without regressing states on late arrivals.
                for status in value.get('statuses',[]):
                    status={**status,'_sender':s['id']}
                    key='status:'+s['id']+':'+hashlib.sha256(json.dumps(status,sort_keys=True).encode()).hexdigest()
                    with self.db() as c:c.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)',(key,'','status',json.dumps(status),'recorded',now().isoformat()))
        return out
    def snapshot(self, companies=None):
        from .pagination import page
        data={}
        with self.db() as c:
            for table in ('senders','campaigns','incidents','appointments','events','jobs'):
                params=[];where='';joins='';order=' ORDER BY '+('created DESC,id DESC' if table=='events' else 'due DESC,id DESC' if table=='campaigns' else 'id DESC')
                if companies is not None:
                    if not companies:data[table]=[];continue
                    marks=','.join('?' for _ in companies)
                    if table in ('senders','campaigns'):where=' WHERE company IN ('+marks+')';params=list(companies)
                    elif table=='events':joins=' JOIN threads t ON t.id=events.thread';where=' WHERE t.company IN ('+marks+')';params=list(companies);order=' ORDER BY events.created DESC,events.id DESC'
                    elif table=='jobs':joins=' JOIN campaigns ca ON ca.id=jobs.campaign';where=' WHERE ca.company IN ('+marks+')';params=list(companies);order=' ORDER BY jobs.id DESC'
                data[table]=[dict(r) for r in c.execute('SELECT '+table+'.* FROM '+table+joins+where+order+' LIMIT 500',params)]
        data['threads']=page(self,'threads',companies,500)['items']
        return data
