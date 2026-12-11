import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from datetime import datetime, timezone
from .core import Store, parse_eml, MADRID
from .materials import Materials
from .asana_followup import sync_one

ROOT=Path(__file__).resolve().parent.parent


def load_env():
    # The F1 cloud image must never load the legacy privileged env file.
    if os.getenv('DEPLOYMENT_ROLE')=='cloud':return
    path=ROOT/'.env'
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line=line.strip()
            if not line or line.startswith('#') or '=' not in line:continue
            key,value=line.split('=',1);os.environ.setdefault(key.strip(),value.strip().strip('\"').strip("'"))


def handler(store,password,meta_secret,verify_token):
    materials=Materials(store)
    attempts={};lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass  # Never log authorization or webhook bodies.
        def reply(self,status,data,kind='application/json'):
            raw=(json.dumps(data,ensure_ascii=False) if kind=='application/json' else data).encode()
            self.send_response(status);self.send_header('Content-Type',kind+'; charset=utf-8')
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' https:; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        def auth(self):
            ip=self.client_address[0]
            with lock:
                count,until=attempts.get(ip,(0,0))
                if count>=10 and time.monotonic()<until:
                    self.reply(429,{'error':'Espera antes de reintentar'});return False
            try:
                scheme,value=self.headers.get('Authorization','').split(' ',1)
                user,pwd=base64.b64decode(value,validate=True).decode().split(':',1)
                valid=scheme=='Basic' and user=='equipo' and hmac.compare_digest(pwd,password)
            except (ValueError,UnicodeError):valid=False
            if valid:
                with lock:attempts.pop(ip,None)
                return True
            with lock:attempts[ip]=(count+1 if time.monotonic()<until else 1,time.monotonic()+60)
            self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Patrimonio Plus"');self.send_header('Content-Length','0');self.end_headers();return False
        def do_GET(self):
            path=urlsplit(self.path)
            if path.path=='/health':return self.reply(200,{'ok':True,'mode':'simulation','external_sends':False})
            if path.path=='/webhooks/meta':
                q=parse_qs(path.query)
                if verify_token and q.get('hub.mode')==['subscribe'] and hmac.compare_digest(q.get('hub.verify_token',[''])[0],verify_token):return self.reply(200,q.get('hub.challenge',[''])[0],'text/plain')
                return self.reply(403,{'error':'Verificación incorrecta'})
            if path.path.startswith('/d/'):
                page=materials.public(path.path[3:])
                return self.reply(200,page,'text/html') if page else self.reply(404,'Dossier no disponible','text/plain')
            if path.path=='/dossier.css':return self.reply(200,(ROOT/'cloud/dossier.css').read_text(encoding='utf-8'),'text/css')
            if not self.auth():return
            if path.path=='/api/state':
                snapshot=store.snapshot()
                with store.db() as c:
                    snapshot['materials']=[{'campaign':r['campaign'],'slug':r['slug'],'published':r['published']} for r in c.execute('SELECT campaign,slug,published FROM materials')]
                    snapshot['followups']=[dict(r) for r in c.execute('SELECT key,campaign,state,remote_id FROM followups LIMIT 500')]
                snapshot['capabilities']={'materials':True,'brochure_prompt':True,'template_copy':True,'linkedin_manual':True,'autonomous_chatbot':False,'campaign_delivery':False,'asana_adapter':bool(os.getenv('ASANA_TOKEN'))}
                return self.reply(200,snapshot)
            if path.path=='/api/materials':
                try:return self.reply(200,materials.get(parse_qs(path.query).get('campaign',[''])[0]))
                except ValueError as e:return self.reply(404,{'error':str(e)})
            static={'/':'panel.html','/panel.js':'panel.js','/panel.css':'panel.css'}
            if path.path in static:
                kinds={'/':'text/html','/panel.js':'application/javascript','/panel.css':'text/css'}
                return self.reply(200,(ROOT/'cloud'/static[path.path]).read_text(encoding='utf-8'),kinds[path.path])
            self.reply(404,{'error':'No encontrado'})
        def do_POST(self):
            path=urlsplit(self.path).path
            if path!='/webhooks/meta' and not self.auth():return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=2_000_000:raise ValueError('Tamaño no permitido')
                raw=self.rfile.read(size)
                if path=='/webhooks/meta':
                    store.webhook(raw,self.headers.get('X-Hub-Signature-256',''),meta_secret)
                    return self.reply(200,{'ok':True})
                # JSON-only mutations plus a same-origin custom header prevent CSRF.
                if self.headers.get('X-Panel-Request')!='1' or self.headers.get('Content-Type','').split(';')[0]!='application/json':raise PermissionError('Solicitud del panel requerida')
                origin=self.headers.get('Origin')
                if origin and urlsplit(origin).netloc!=self.headers.get('Host'):raise PermissionError('Origen incorrecto')
                d=json.loads(raw)
                if path=='/api/materials':return self.reply(200,materials.save(d))
                elif path=='/api/materials/publish':materials.publish(d['campaign'],d['enabled'])
                elif path=='/api/followups/sync':return self.reply(200,sync_one(materials,d['key']))
                elif path=='/api/campaigns/content':
                    with store.db() as c:
                        r=c.execute('SELECT state FROM campaigns WHERE id=?',(d['id'],)).fetchone()
                        if not r or r['state'] not in ('draft','paused','expired'):raise ValueError('Pausa la campaña antes de editar')
                        c.execute("UPDATE campaigns SET content=?,state='draft',approved_at=NULL WHERE id=?",(json.dumps(d['content'],ensure_ascii=False),d['id']))
                        store.audit(c,'content_edited',{'id':d['id']})
                elif path=='/api/senders':store.add_sender(d)
                elif path=='/api/threads/control':store.control(d['id'],d['control'])
                elif path=='/api/threads/optout':store.stop(d['id'])
                elif path=='/api/campaigns':
                    if 'local_due' in d:
                        naive=datetime.fromisoformat(d.pop('local_due'))
                        if naive.tzinfo is not None:raise ValueError('Usa hora local sin zona en el formulario')
                        dt=naive.replace(tzinfo=MADRID)
                        if dt.astimezone(timezone.utc).astimezone(MADRID).replace(tzinfo=None)!=naive:raise ValueError('Hora inexistente por cambio horario')
                        if dt.utcoffset()!=naive.replace(tzinfo=MADRID,fold=1).utcoffset():raise ValueError('Hora ambigua por cambio horario: elige otra hora')
                        d['due']=dt.isoformat()
                    store.campaign(d)
                elif path=='/api/campaigns/approve':store.approve(d['id'])
                elif path=='/api/campaigns/action':store.change_campaign(d['id'],d['action'],d.get('due'))
                elif path=='/api/settings':store.configure(d['key'],d['value'])
                elif path=='/api/appointments':store.appointment(d)
                elif path=='/api/test/incoming':return self.reply(200,store.ingest(d['sender'],d['destination'],d['id'],d.get('kind','text'),{'text':d['text']}))
                elif path=='/api/test/eml':return self.reply(200,parse_eml(d['eml'].encode()))
                else:return self.reply(404,{'error':'No encontrado'})
                return self.reply(200,{'ok':True})
            except PermissionError as e:self.reply(403,{'error':str(e)})
            except (ValueError,KeyError,TypeError) as e:self.reply(400,{'error':str(e)})
            except Exception:
                store.incident('server-error','technical','Fallo interno del servidor; revisar registro privado, sin reenvío automático')
                self.reply(500,{'error':'Incidencia registrada; no repetir envíos'})
    return Handler


def main():
    load_env()
    if os.getenv('APP_MODE','simulation')!='simulation' or os.getenv('SEND_ENABLED','false').lower()!='false':
        raise SystemExit('Esta entrega es de pruebas. El modo real todavía no está habilitado.')
    password=os.getenv('PANEL_PASSWORD','')
    if len(password)<16:raise SystemExit('Configura PANEL_PASSWORD con al menos 16 caracteres en .env')
    data=Path(os.getenv('DATA_DIR',str(ROOT/'data')));data.mkdir(parents=True,exist_ok=True)
    store=Store(data/'cloud.sqlite')
    stop=threading.Event()
    def worker():
        while not stop.wait(10):
            try:store.tick()
            except Exception:store.incident('scheduler-error','technical','Error del planificador; revisar, no reenviar')
    threading.Thread(target=worker,daemon=True).start()
    server=ThreadingHTTPServer((os.getenv('HOST','127.0.0.1'),int(os.getenv('PORT','8080'))),handler(store,password,os.getenv('META_APP_SECRET',''),os.getenv('META_VERIFY_TOKEN','')))
    print('Panel de pruebas: http://127.0.0.1:8080 · usuario equipo · SIN envíos externos')
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:stop.set();server.server_close()

if __name__=='__main__':main()
