"""Structured capture in PostgreSQL; no Airtable or publication of candidates."""
import hashlib,json,secrets,zipfile,io,math,re
from datetime import datetime
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
from xml.sax.saxutils import escape
from ..core import now,MADRID

def canonical(url):
 p=urlsplit(url)
 if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443):raise ValueError('Enlace HTTPS público requerido')
 host=p.hostname.lower()
 import ipaddress
 try:ipaddress.ip_address(host);raise ValueError('No se admiten direcciones IP en anuncios')
 except ValueError as e:
  if str(e)=='No se admiten direcciones IP en anuncios':raise
 if '.' not in host or host in ('localhost','host.docker.internal') or host.endswith(('.local','.internal')):raise ValueError('Host no público')
 query=[(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
 return urlunsplit(('https',host,p.path.rstrip('/') or '/',urlencode(sorted(query)),''))
def ingest(store,company,search,rows,*,complete=False):
 if type(company) is not int or company<=0 or not isinstance(rows,list) or len(rows)>10000:raise ValueError('Lote no válido')
 normalized=[]
 for row in rows:
  if not isinstance(row,dict):raise ValueError('Candidato no válido')
  url=canonical(row['url']);source=str(row.get('source') or urlsplit(url).hostname)[:150];external=str(row.get('external_id') or url)[:1000]
  price=row.get('price')
  if price is not None and (type(price) not in (int,float) or not math.isfinite(price) or price<0):raise ValueError('Precio inválido')
  data={k:row.get(k) for k in ('reference','price','municipality','province','area','description','valuation','net_return_pct','followup')};data.update(url=url,source=source,external_id=external)
  data['description']=str(data.get('description') or '')[:4000]
  normalized.append(data)
 stamp=now().isoformat();stats={'search':search,'new':0,'price_changes':0,'duplicates':0,'missing':0,'unverifiable':0,'new_ids':[]};seen=set()
 with store.db() as c:
  c.execute('BEGIN IMMEDIATE')
  for data in normalized:
   key=hashlib.sha256((str(company)+'|'+data['url']).encode()).hexdigest()
   identity=c.execute('SELECT * FROM v3_capture_candidates WHERE company=? AND source=? AND external_id=?',(company,data['source'],data['external_id'])).fetchone()
   by_url=c.execute('SELECT * FROM v3_capture_candidates WHERE id=? AND company=?',(key,company)).fetchone()
   if identity and by_url and identity['id']!=by_url['id']:raise ValueError('Identidad externa y URL corresponden a candidatos distintos; revisar sin fusionar')
   old=identity or by_url
   if old:key=old['id']
   if key in seen:stats['duplicates']+=1;continue
   seen.add(key)
   if old:
    prior=json.loads(old['data'])
    if prior.get('price')!=data.get('price'):
     observation=hashlib.sha256((key+'|'+stamp+'|'+str(data.get('price'))).encode()).hexdigest();c.execute('INSERT OR IGNORE INTO v3_capture_observations VALUES(?,?,?,?,?,?)',(observation,company,key,'price_change',json.dumps({'before':prior.get('price'),'after':data.get('price')}),stamp));stats['price_changes']+=1
    else:stats['duplicates']+=1
    merged={**prior,**{k:v for k,v in data.items() if v is not None}};merged['searches']=sorted(set(prior.get('searches',[])+[search]))
    c.execute("UPDATE v3_capture_candidates SET data=?,state=?,last_seen=? WHERE id=?",(json.dumps(merged,ensure_ascii=False),'active' if old['state']=='missing_unconfirmed' else old['state'],stamp,key))
   else:
    data['searches']=[search];c.execute('INSERT INTO v3_capture_candidates VALUES(?,?,?,?,?,?,?,?,?)',(key,company,data['source'],data['external_id'],json.dumps(data,ensure_ascii=False),'active','pending_validation',stamp,stamp));stats['new']+=1;stats['new_ids'].append(key)
  if complete:
   # Only an explicitly complete, successful snapshot proves disappearance.
   for old in c.execute("SELECT id,data FROM v3_capture_candidates WHERE company=? AND state='active'",(company,)).fetchall():
    data=json.loads(old['data'])
    if data.get('searches')==[search] and old['id'] not in seen:
     c.execute("UPDATE v3_capture_candidates SET state='missing_unconfirmed' WHERE id=?",(old['id'],));stats['missing']+=1
     c.execute('INSERT INTO v3_capture_observations VALUES(?,?,?,?,?,?)',(secrets.token_hex(16),company,old['id'],'missing_unconfirmed',json.dumps({'search':search}),stamp))
  run=secrets.token_hex(16);c.execute('INSERT INTO v3_capture_runs VALUES(?,?,?,?,?,?)',(run,company,search,'completed',json.dumps(stats),stamp))
  day=now().astimezone(MADRID).date().isoformat();prior=c.execute('SELECT data FROM v3_capture_reports WHERE company=? AND day=?',(company,day)).fetchone();report=json.loads(prior[0]) if prior else {'runs':[]};report['runs'].append(stats)
  identifier=hashlib.sha256((str(company)+'|'+day).encode()).hexdigest()
  c.execute("INSERT INTO v3_capture_reports VALUES(?,?,?,?,NULL,'pending','pending','') ON CONFLICT(company,day) DO UPDATE SET data=excluded.data,document_state='pending',asana_state='pending'",(identifier,company,day,json.dumps(report,ensure_ascii=False)))
 return stats

def workbook(store,company):
 with store.db() as c:rows=[dict(r) for r in c.execute('SELECT * FROM v3_capture_candidates WHERE company=? ORDER BY first_seen,id',(company,))]
 headers=['ID','Referencia','Precio','Municipio','Provincia','Superficie','Estado','Prioridad','Valoración','Rentabilidad neta % (declarada, no verificada)','Fuente','URL','Primera detección','Última detección','Seguimiento']
 values=[headers]
 for row in rows:
  d=json.loads(row['data']);values.append([row['id'],d.get('reference'),d.get('price'),d.get('municipality'),d.get('province'),d.get('area'),row['state'],row['priority'],d.get('valuation'),d.get('net_return_pct'),row['source'],d.get('url'),row['first_seen'],row['last_seen'],d.get('followup')])
 xml=['<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
 for n,row in enumerate(values,1):
  xml.append('<row r="'+str(n)+'">')
  for v in row:xml.append('<c t="inlineStr"><is><t xml:space="preserve">'+escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '',str(v if v is not None else '')))+'</t></is></c>')
  xml.append('</row>')
 xml.append('</sheetData></worksheet>');buf=io.BytesIO()
 with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
  z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
  z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
  z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Captación acumulada" sheetId="1" r:id="r1"/></sheets></workbook>')
  z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
  z.writestr('xl/worksheets/sheet1.xml',''.join(xml))
 return buf.getvalue()
