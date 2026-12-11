"""Small dependency-free accounting exports; strings never become formulas."""
import io,zipfile,textwrap
from xml.sax.saxutils import escape

def xlsx(rows):
    output=io.BytesIO()
    def cell(value,index):
        col='';n=index+1
        while n:n,r=divmod(n-1,26);col=chr(65+r)+col
        if isinstance(value,(int,float)):return f'<c r="{col}{{row}}"><v>{value}</v></c>'
        text=''.join(c for c in str(value if value is not None else 'Sin dato') if ord(c)>=32 or c in '\n\t')
        return f'<c r="{col}{{row}}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'
    data=''.join('<row r="'+str(i)+'">'+''.join(cell(v,j).replace('{row}',str(i)) for j,v in enumerate(row))+'</row>' for i,row in enumerate(rows,1))
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Horas de personal" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+data+'</sheetData></worksheet>')
    return output.getvalue()

def pdf(rows):
    lines=[]
    for row in rows:lines.extend(textwrap.wrap(' | '.join(str(v if v is not None else 'Sin dato') for v in row),115) or [''])
    chunks=[lines[i:i+48] for i in range(0,len(lines),48)] or [[]];objects=[b'',b'',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>'];kids=[]
    for chunk in chunks:
        content=b'BT /F1 9 Tf 35 805 Td 14 TL\n'
        for line in chunk:
            value=line.encode('cp1252','replace').replace(b'\\',b'\\\\').replace(b'(',b'\\(').replace(b')',b'\\)');value=bytes(c for c in value if c>=32)
            content+=b'('+value+b') Tj T*\n'
        content+=b'ET';page=len(objects)+1;stream=page+1;kids.append(str(page)+' 0 R')
        objects.extend([f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {stream} 0 R >>'.encode(),b'<< /Length '+str(len(content)).encode()+b' >>\nstream\n'+content+b'\nendstream'])
    objects[0]=b'<< /Type /Catalog /Pages 2 0 R >>';objects[1]=f'<< /Type /Pages /Kids [{" ".join(kids)}] /Count {len(kids)} >>'.encode();out=b'%PDF-1.4\n';offsets=[0]
    for i,obj in enumerate(objects,1):offsets.append(len(out));out+=f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n'
    at=len(out);out+=f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode()+b''.join(f'{n:010d} 00000 n \n'.encode() for n in offsets[1:]);out+=f'trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{at}\n%%EOF'.encode();return out
