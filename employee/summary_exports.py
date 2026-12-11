"""Simple accounting summary. Source intervals remain available in audit exports."""
import io, zipfile, re, math
from datetime import date
from zoneinfo import ZoneInfo
from datetime import datetime
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET

DAYS=('Lunes','Martes','Miércoles','Jueves','Viernes','Sábado','Domingo')

def display(seconds):
    n=max(0,round(seconds));h,n=divmod(n,3600);m,s=divmod(n,60)
    return f'{h} h {m:02d} min'+(f' {s:02d} s' if s else '')

def label(d):
    x=date.fromisoformat(d);return DAYS[x.weekday()]+', '+x.strftime('%d/%m/%Y')

def summary(reports,start,end):
    result=[]
    for r in reports:
        employee=r['employee'];entries=[];unconfirmed=False;incomplete=False
        today=datetime.now(ZoneInfo(r.get('timezone') or 'Europe/Madrid')).date().isoformat()
        for d in r['days']:
            if d['date']>today:continue
            seconds=float(d['worked_seconds'] or 0)
            if d.get('incomplete'):incomplete=True
            if any(x.get('sync_state')!='confirmed' for x in d.get('intervals',[])):unconfirmed=True
            if seconds>0:entries.append({'date':d['date'],'label':label(d['date']),'seconds':seconds,'hours':display(seconds)})
        total=sum(d['seconds'] for d in entries);warnings=[]
        if incomplete:warnings.append('Hay fichajes abiertos; solo se suman los tramos cerrados.')
        if unconfirmed:warnings.append('Contiene fichajes pendientes de confirmar en Odoo.')
        result.append({'name':employee['name'],'company_name':employee.get('company_name') or 'Empresa pendiente de verificar','days':len(entries),'total_seconds':total,'total_text':display(total),'entries':entries,'warning':' '.join(warnings)})
    return {'start':start,'end':end,'employees':result}

def make_xlsx(data):
    from .exports import xlsx
    rows=[];styles=[];merges=[]
    def add(row,style=0,merge=False):
        rows.append(row);styles.append(style)
        if merge:merges.append(f'A{len(rows)}:B{len(rows)}')
    add(['PATRIMONIO PLUS  |  PERSONAL'],1,True)
    add(['Informe de horas trabajadas'],2,True)
    add(['Periodo: '+data['start']+' — '+data['end']],0,True)
    add([])
    for p in data['employees']:
        add([p['name']],1,True);add([p['company_name']],0,True)
        add(['Días trabajados',p['days']],3);add(['Horas totales',p['total_seconds']/86400],4)
        add(['Fecha','Horas trabajadas'],2)
        for d in p['entries']:add([d['label'],d['seconds']/86400],5)
        if not p['entries']:add(['Sin jornadas cerradas en el periodo'],0,True)
        if p['warning']:add([p['warning']],6,True)
        add([])
    if not data['employees']:add(['Sin empleados en la selección'],0,True)
    original=io.BytesIO(xlsx(rows));out=io.BytesIO()
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'; ET.register_namespace('',ns)
    q=lambda tag:'{'+ns+'}'+tag
    with zipfile.ZipFile(original) as zin,zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as zout:
        for name in zin.namelist():
            raw=zin.read(name)
            if name=='xl/worksheets/sheet1.xml':
                root=ET.fromstring(raw);columns=ET.Element(q('cols'))
                for i,w in [(1,65),(2,25)]:ET.SubElement(columns,q('col'),{'min':str(i),'max':str(i),'width':str(w),'customWidth':'1'})
                root.insert(0,columns)
                for i,row in enumerate(root.find(q('sheetData'))):
                    style=styles[i]
                    if style==6:row.set('ht','32');row.set('customHeight','1')
                    elif style in (1,2):row.set('ht','24');row.set('customHeight','1')
                    for j,cell in enumerate(row):
                        cell.set('s',str(7 if style==4 and j==1 else 3 if style==4 else 8 if style==5 and j==1 else 0 if style==5 else style))
                if merges:
                    mc=ET.SubElement(root,q('mergeCells'),{'count':str(len(merges))})
                    for m in merges:ET.SubElement(mc,q('mergeCell'),{'ref':m})
                raw=ET.tostring(root,encoding='utf-8',xml_declaration=True)
            elif name=='[Content_Types].xml':raw=raw.replace(b'</Types>',b'<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
            elif name=='xl/_rels/workbook.xml.rels':raw=raw.replace(b'</Relationships>',b'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
            zout.writestr(name,raw)
        fonts='<fonts count="3"><font><sz val="11"/><name val="Calibri"/><color rgb="FF18323E"/></font><font><b/><sz val="13"/><name val="Calibri"/><color rgb="FFFFFFFF"/></font><font><b/><sz val="12"/><name val="Calibri"/><color rgb="FF174F45"/></font></fonts>'
        fills='<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF174F45"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEAF3EF"/><bgColor indexed="64"/></patternFill></fill></fills>'
        def xf(font=0,fill=0,num=0,wrap=False):return f'<xf numFmtId="{num}" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" applyFont="1" applyFill="1" applyNumberFormat="1" applyAlignment="1"><alignment vertical="center" wrapText="{int(wrap)}"/></xf>'
        xml=f'<styleSheet xmlns="{ns}"><numFmts count="1"><numFmt numFmtId="164" formatCode="[h]:mm:ss"/></numFmts>{fonts}{fills}<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="9">'+''.join([xf(),xf(1,2),xf(2,3),xf(2),xf(2),xf(),xf(wrap=True),xf(2,num=164),xf(num=164)])+'</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
        zout.writestr('xl/styles.xml',xml)
    return out.getvalue()

def make_pdf(data):
    """A4, readable grouped totals; no dependency beyond Python."""
    pages=[];commands=[];y=0
    def esc(s):return str(s).encode('cp1252','replace').replace(b'\\',b'\\\\').replace(b'(',b'\\(').replace(b')',b'\\)').replace(b'\n',b' ')
    def text(x,y,s,size=11,bold=False,color='0.09 0.20 0.24'):
        commands.append(f'{color} rg BT /{"F2" if bold else "F1"} {size} Tf 1 0 0 1 {x} {y} Tm '.encode()+b'('+esc(s)+b') Tj ET')
    def rect(x,y,w,h,color):commands.append(f'{color} rg {x} {y} {w} {h} re f'.encode())
    def line(x1,y1,x2,y2):commands.append(f'0.85 0.90 0.89 RG 0.5 w {x1} {y1} m {x2} {y2} l S'.encode())
    def newpage():
        nonlocal commands,y
        if commands:
            text(44,34,'Patrimonio Plus  |  Personal',9,color='0.38 0.46 0.49');text(510,34,str(len(pages)+1),9);pages.append(b'\n'.join(commands))
        commands=[];rect(0,790,595,52,'0.09 0.31 0.27');text(44,811,'patrimonio plus  |  PERSONAL',14,True,'1 1 1')
        text(44,755,'Informe de horas trabajadas',22,True);text(44,731,'Periodo: '+data['start']+'  -  '+data['end'],11);y=696
    def person_header(p,continuation=False):
        nonlocal y
        if y<166:newpage()
        name=p['name'][:80]+(' (continuación)' if continuation else '');text(44,y,name,14 if len(name)<=55 else 10,True);y-=20;text(44,y,p['company_name'][:90],10);y-=20
        rect(44,y-35,507,38,'0.92 0.96 0.94');text(54,y-20,f"{p['days']} {'día trabajado' if p['days']==1 else 'días trabajados'}",12,True);text(315,y-20,p['total_text'],12,True);y-=57
        text(54,y,'Fecha',10,True);text(360,y,'Horas trabajadas',10,True);y-=9;line(44,y,551,y);y-=19
    newpage()
    for p in data['employees']:
        person_header(p)
        for d in p['entries']:
            if y<83:newpage();person_header(p,True)
            text(54,y,d['label']);text(360,y,d['hours']);line(44,y-7,551,y-7);y-=24
        if not p['entries']:text(54,y,'Sin jornadas cerradas en el periodo',10);y-=22
        if p['warning']:
            import textwrap
            for msg in textwrap.wrap(p['warning'],92):
                if y<80:newpage()
                text(44,y,msg,9,color='0.44 0.30 0.12');y-=14
        y-=20
    if not data['employees']:text(44,y,'Sin empleados en la selección')
    text(44,34,'Patrimonio Plus  |  Personal',9,color='0.38 0.46 0.49');text(510,34,str(len(pages)+1),9);pages.append(b'\n'.join(commands))
    objs=[b'',b'',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>'];kids=[]
    for stream in pages:
        page=len(objs)+1;kids.append(f'{page} 0 R');objs.extend([f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {page+1} 0 R >>'.encode(),f'<< /Length {len(stream)} >>\nstream\n'.encode()+stream+b'\nendstream'])
    objs[0]=b'<< /Type /Catalog /Pages 2 0 R >>';objs[1]=f'<< /Type /Pages /Kids [{" ".join(kids)}] /Count {len(kids)} >>'.encode();pdf=b'%PDF-1.4\n';offsets=[]
    for i,obj in enumerate(objs,1):offsets.append(len(pdf));pdf+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    xref=len(pdf);pdf+=f'xref\n0 {len(objs)+1}\n0000000000 65535 f \n'.encode()+b''.join(f'{x:010d} 00000 n \n'.encode() for x in offsets)+f'trailer << /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF'.encode();return pdf
