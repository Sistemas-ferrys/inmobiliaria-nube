"""Captación diaria: checkpoints locales, candidatos y documentos privados en Odoo."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
from statistics import median
import zipfile
from xml.sax.saxutils import escape
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if (ROOT/'Preparar_PC/navegadores').exists():
    os.environ.setdefault('PLAYWRIGHT_BROWSERS_PATH',str(ROOT/'Preparar_PC/navegadores'))
sys.path.insert(0, str(ROOT))
from mvp import settings, save_json


def now():
    return datetime.now(ZoneInfo('Europe/Madrid')).isoformat(timespec='seconds')


def paths():
    cfg = settings()
    scope = hashlib.sha256((os.getenv('ODOO_URL', '')+'|'+os.getenv('ODOO_DB', '')+'|'+str(cfg.get('company_id'))).encode()).hexdigest()[:12]
    folder = ROOT / cfg['data_dir'] / ('captacion-' + scope)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


class Lock:
    """OS releases SQLite lock on crash; no unsafe timeout stealing."""
    def __init__(self, path): self.path = path
    def __enter__(self):
        self.db = sqlite3.connect(self.path, timeout=0)
        try:
            self.db.execute('CREATE TABLE IF NOT EXISTS mutex (id INTEGER)')
            self.db.execute('BEGIN EXCLUSIVE')
        except sqlite3.OperationalError:
            self.db.close()
            raise RuntimeError('La captación ya está ejecutándose en este equipo.') from None
        return self
    def __exit__(self, *args): self.db.rollback(); self.db.close()


class Odoo:
    def __init__(self):
        self.cfg = settings()
        self.url = os.environ.get('ODOO_URL', '').rstrip('/')
        self.database = os.environ.get('ODOO_DB', '')
        self.key = os.environ.get('ODOO_API_KEY', '')
        if not self.url.startswith('https://') or not self.database or not self.key:
            raise RuntimeError('Informática debe configurar la conexión de Odoo en .env.')
        self.uid = self.rpc('common', 'authenticate', [self.database, os.getenv('ODOO_LOGIN'), self.key, {}])
        if not self.uid: raise RuntimeError('Odoo no ha aceptado las credenciales.')
    def rpc(self, service, method, args):
        body = json.dumps({'jsonrpc':'2.0','method':'call','id':1,'params':{'service':service,'method':method,'args':args}}).encode()
        req = urllib.request.Request(self.url+'/jsonrpc', body, {'Content-Type':'application/json'})
        with urllib.request.urlopen(req, timeout=60) as response: result = json.load(response)
        if result.get('error'): raise RuntimeError('Odoo rechazó la operación. Revisar permisos, Documentos y configuración.')
        return result['result']
    def call(self, model, method, args=None, **kwargs):
        context = {'lang':'es_ES'}
        if self.cfg.get('company_id'): context['allowed_company_ids'] = [int(self.cfg['company_id'])]
        return self.rpc('object','execute_kw',[self.database,self.uid,self.key,model,method,args or [],{'context':context,**kwargs}])
    def check_documents(self):
        fields = self.call('documents.document','fields_get',[],attributes=['type','required'])
        if 'attachment_id' not in fields: raise RuntimeError('Esta versión de Documentos requiere adaptar el enlace al archivo.')
        for mode in ('read', 'create', 'write'):
            if not self.call('documents.document','check_access_rights',[mode],raise_exception=False):
                raise RuntimeError('El usuario técnico necesita permisos de lectura, creación y escritura en Documentos.')
        return fields
    def upload(self, file, state, checkpoint):
        fields = self.check_documents()
        name = file.name
        domain = [('name','=',name),('create_uid','=',self.uid)]
        docs = self.call('documents.document','search_read',[domain],fields=['id','attachment_id'],limit=2)
        if len(docs)>1: raise RuntimeError('Hay documentos duplicados con este nombre: revisar antes de continuar.')
        attachment = state.get('attachment_id')
        if docs:
            relation = docs[0].get('attachment_id')
            attachment = relation[0] if isinstance(relation,list) else relation
        values = {'name':name,'datas':base64.b64encode(file.read_bytes()).decode(),
                  'mimetype':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
        if attachment:
            self.call('ir.attachment','write',[[attachment],values])
        else:
            # Reconcile a prior timeout after attachment creation, before creating another.
            found = self.call('ir.attachment','search',[[('name','=',name),('create_uid','=',self.uid)]],limit=2)
            if len(found)>1: raise RuntimeError('Adjuntos duplicados pendientes de revisión.')
            attachment = found[0] if found else self.call('ir.attachment','create',[{**values,'type':'binary','public':False}])
            if found: self.call('ir.attachment','write',[[attachment],values])
            state['attachment_id'] = attachment
            save_json(checkpoint,state)
        if docs: doc_id = docs[0]['id']
        else:
            vals = {'name':name,'attachment_id':attachment}
            if 'owner_id' in fields: vals['owner_id'] = self.uid
            if 'company_id' in fields and self.cfg.get('company_id'): vals['company_id'] = int(self.cfg['company_id'])
            doc_id = self.call('documents.document','create',[vals])
        state['document_id'] = doc_id
        state['document_url'] = self.url+'/odoo/documents/'+str(doc_id)
        save_json(checkpoint,state)
        return doc_id


def prepare():
    """One-time technician migration; daily work never reads Airtable."""
    folder = paths()
    config = ROOT/'captacion'/'busquedas.json'
    if not config.exists():
        from captacion import adaptadores as a
        records = a.get_records_airtable()
        searches = []
        for r in records:
            f = r.get('fields',{})
            if f.get('Activa') and f.get('Portal') and f.get('Búsqueda exacta'):
                searches.append({'portal':f['Portal'],'url':f['Búsqueda exacta'],
                    'clave':f.get('Clave búsqueda',r['id']),'tipo_busqueda':f.get('Tipo','')})
        if not searches: raise RuntimeError('No hay búsquedas activas para importar. Informática debe revisar la tabla de búsquedas.')
        save_json(config,searches)
    searches = json.loads(config.read_text(encoding='utf-8'))
    if not searches: raise RuntimeError('No hay búsquedas configuradas.')
    Odoo().check_documents()
    print('Preparación correcta. Búsquedas guardadas localmente; captación diaria sin Airtable.', flush=True)


def operation(row):
    text = str(row.get('tipo_busqueda',''))+' '+str(row.get('url',''))
    text = text.lower()
    rent = any(s in text for s in ('alquiler','alquilar','rent'))
    sale = any(s in text for s in ('venta','comprar','sale'))
    return 'Alquiler' if rent and not sale else 'Venta' if sale and not rent else 'Por confirmar'


def assess(rows):
    """Unknown operation/zone and occupied/auction titles are not priced as standard stock."""
    for r in rows:
        r['operacion'] = operation(r)
        r['posible_duplicado'] = ''
        r['oportunidad'] = ''
    for r in rows:
        surface,price = r.get('superficie_m2'),r.get('precio')
        if not surface or not price or surface<=0 or price<=0: continue
        candidates = [x for x in rows if x is not r and x.get('portal')!=r.get('portal')
          and r.get('direccion') and x.get('direccion')==r.get('direccion')
          and x.get('ubicacion')==r.get('ubicacion') and x.get('tipo_activo')==r.get('tipo_activo')
          and x['operacion']==r['operacion'] and x.get('superficie_m2')
          and abs(x['superficie_m2']/surface-1)<=.05 and x.get('precio') and abs(x['precio']/price-1)<=.05]
        if candidates: r['posible_duplicado'] = ', '.join(x['id_unico'] for x in candidates)
    for r in rows:
        surface,price=r.get('superficie_m2'),r.get('precio')
        if not surface or not price or surface<=0 or price<=0: continue
        if r.get('ultima_deteccion') and r['ultima_deteccion'] != now()[:10]: continue
        if r['operacion']=='Por confirmar' or not r.get('ubicacion') or r.get('clasificacion_activo')!='REO': continue
        comparable = [x['precio']/x['superficie_m2'] for x in rows if x is not r
          and x.get('operacion')==r['operacion'] and x.get('ubicacion')==r['ubicacion']
          and x.get('tipo_activo')==r.get('tipo_activo') and x.get('clasificacion_activo')=='REO'
          and x.get('superficie_m2') and .8<=x['superficie_m2']/surface<=1.2
          and x.get('precio') and x['precio']>0 and not x.get('posible_duplicado')
          and x.get('ultima_deteccion')==r.get('ultima_deteccion')]
        if len(comparable)>=5 and price/surface <= median(comparable)*.8:
            r['oportunidad'] = 'Revisar: ≥20% bajo mediana de '+str(len(comparable))+' comparables del municipio, tipo, operación y superficie similar. No es tasación.'
    return rows


COLUMNS = [('id_unico','ID'),('portal','Portal'),('referencia','Referencia'),('operacion','Operación'),
 ('ubicacion','Municipio'),('direccion','Dirección'),('tipo_activo','Tipo'),('clasificacion_activo','Situación'),
 ('precio','Precio EUR'),('superficie_m2','Superficie m²'),('url','Anuncio'),('oportunidad','Motivo para revisar'),
 ('posible_duplicado','Posible duplicado'),('primera_deteccion','Primera detección'),('ultima_deteccion','Última detección'),
 ('titulo','Título'),('observaciones_auto','Observaciones'),('url_maps','Mapa')]


def workbook(path, rows, report):
    """Portable XLSX writer: all external text is inlineStr, never executable formulas."""
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    def col(n):
        out=''
        while n: n,m=divmod(n-1,26); out=chr(65+m)+out
        return out
    def sheet(data):
        body=[]
        for i,row in enumerate(data,1):
            cells=[]
            for j,v in enumerate(row,1):
                ref=col(j)+str(i)
                if isinstance(v,(float,int)) and not isinstance(v,bool): cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                else:
                    text=''.join(c for c in str(v or '') if ord(c)>=32 or c in '\n\t')[:32767]
                    cells.append(f'<c r="{ref}" t="inlineStr" s="{1 if i==1 else 0}"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
            body.append(f'<row r="{i}">'+''.join(cells)+'</row>')
        return f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="30" width="24" customWidth="1"/></cols><sheetData>'+''.join(body)+f'</sheetData><autoFilter ref="A1:{col(len(data[0]))}{len(data)}"/></worksheet>'
    tables = [[label for _,label in COLUMNS]]+[[r.get(key,'') for key,_ in COLUMNS] for r in rows]
    audit = [['Portal','Búsqueda','Estado','Inmuebles','Detalle']]+[[r.get(k,'') for k in ('portal','clave','status','count','error')] for r in report]
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'+''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in (1,2))+'</Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Candidatos" sheetId="1" r:id="rId1"/><sheet name="Resultado búsquedas" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in (1,2))+'<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml',f'<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF21543B"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" xfId="0"/><xf fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        z.writestr('xl/worksheets/sheet1.xml',sheet(tables)); z.writestr('xl/worksheets/sheet2.xml',sheet(audit))


def search_worker(search,towns,file):
    from captacion import adaptadores as a
    from playwright.sync_api import sync_playwright
    try:
        if search['portal'] in a.EXCLUIDOS_LOCAL: raise RuntimeError('Portal manual')
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True)
            context=browser.new_context(locale='es-ES',viewport={'width':1600,'height':1000})
            try:
                items=a.scrape_unified(context.new_page(),search)
                items=[x for x in items if x.get('cadiz_ok') and a.norm(x.get('ubicacion')) in towns]
                a.enrich_location_data(context,items)
                for x in items: x['tipo_busqueda']=search.get('tipo_busqueda','')
                result={**search,'status':'OK','rows':items,'count':len(items)}
            finally: context.close(); browser.close()
    except Exception:
        result={**search,'status':'Revisar','rows':[],'count':0,'error':'Portal no disponible, no compatible o extracción incompleta. Revisar adaptador.'}
    save_json(file,result)


def run():
    folder=paths()
    with Lock(folder/'run.lock.sqlite'):
        config=ROOT/'captacion'/'busquedas.json'
        if not config.exists(): raise RuntimeError('Falta la preparación inicial de captación. Contacta con informática.')
        searches=json.loads(config.read_text(encoding='utf-8'))
        if not searches: raise RuntimeError('No hay búsquedas activas.')
        day=now()[:10]
        checkpoint=folder/(day+'.json')
        state=json.loads(checkpoint.read_text()) if checkpoint.exists() else {'day':day,'searches':{},'started':now()}
        status=folder/'estado.json'
        if state.get('complete') and state.get('delivery_version')==3:
            save_json(status,state); print('La captación de hoy ya está completa.',flush=True); return 0
        save_json(status,{'status':'En curso','started':now()})
        from captacion import adaptadores as a
        from playwright.sync_api import sync_playwright
        towns=a.load_poblaciones()
        import multiprocessing
        context_mp=multiprocessing.get_context('spawn')
        for idx,search in enumerate(searches,1):
            key=hashlib.sha256(json.dumps(search,sort_keys=True).encode()).hexdigest()
            if state['searches'].get(key,{}).get('status')=='OK': continue
            print(f"{idx}/{len(searches)} · {search['portal']}",flush=True)
            result_file=folder/(key+'.worker.json')
            result_file.unlink(missing_ok=True)
            worker=context_mp.Process(target=search_worker,args=(search,towns,str(result_file)))
            worker.start(); worker.join(900)
            if worker.is_alive():
                # Stop the whole Chromium process tree on Windows, not only Python.
                import subprocess
                if os.name=='nt': subprocess.run(['taskkill','/PID',str(worker.pid),'/T','/F'],capture_output=True)
                else: worker.terminate()
                worker.join(10)
            if result_file.exists(): result=json.loads(result_file.read_text(encoding='utf-8'))
            else: result={**search,'status':'Revisar','rows':[],'count':0,'error':'Búsqueda interrumpida o tiempo máximo de 15 minutos.'}
            state['searches'][key]=result
            save_json(checkpoint,state)
        catalog_path=folder/'catalogo.json'
        catalog=json.loads(catalog_path.read_text()) if catalog_path.exists() else {}
        seen_urls={x.get('url'):key for key,x in catalog.items()}
        for result in state['searches'].values():
            if result['status']!='OK': continue
            for x in result['rows']:
                key=seen_urls.get(x['url'],x['id_unico'])
                old=catalog.get(key,{})
                catalog[key]={**x,'id_unico':key,'primera_deteccion':old.get('primera_deteccion',day),'ultima_deteccion':day}
                seen_urls[x['url']]=key
        save_json(catalog_path,catalog)
        rows=assess(list(catalog.values()))
        report=list(state['searches'].values())
        file=folder/f'Captacion-{folder.name[-12:]}.xlsx'
        workbook(file,rows,report)
        # The report is the cumulative set first detected today. Retrying after
        # catalog persistence must not erase the new properties from the task.
        state['new_properties']=[r for r in rows if r.get('primera_deteccion')==day]
        state['local_excel']=str(file)
        state['errors']=sum(x['status']!='OK' for x in report)
        state['count']=len(rows)
        state['status']='Parcial: revisar búsquedas' if state['errors'] else 'Completada'
        save_json(checkpoint,state)
        Odoo().upload(file,state,checkpoint)
        from captacion.aviso_asana import notify
        notify(state,checkpoint)
        state['delivery_version']=3
        state['complete']=not state['errors']; state['finished']=now()
        save_json(checkpoint,state); save_json(status,state)
        print(f"{state['status']}. {len(rows)} candidatos. Excel actualizado en Documentos de Odoo y aviso registrado en Asana.",flush=True)
        return 2 if state['errors'] else 0


if __name__=='__main__':
    try:
        if '--preparar' in sys.argv: prepare()
        else: sys.exit(run())
    except Exception as e:
        message=str(e)
        for k,v in os.environ.items():
            if v and any(x in k for x in ('TOKEN','SECRET','KEY','PASSWORD')): message=message.replace(v,'[oculto]')
        try: save_json(paths()/'estado.json',{'status':'Revisar','error':message,'finished':now()})
        except Exception: pass
        print('REVISAR: '+message,flush=True); sys.exit(1)
