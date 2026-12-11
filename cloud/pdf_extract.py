"""Bounded subprocess so malformed PDFs cannot freeze the web worker."""
import resource,sys
from pypdf import PdfReader
resource.setrlimit(resource.RLIMIT_CPU,(20,20))
resource.setrlimit(resource.RLIMIT_AS,(768*1024*1024,768*1024*1024))
reader=PdfReader(sys.argv[1],strict=False)
if reader.is_encrypted or len(reader.pages)>100:raise SystemExit(2)
parts=[];length=0
for page in reader.pages:
    text=page.extract_text() or '';parts.append(text);length+=len(text)
    if length>=40000:break
sys.stdout.write('\n'.join(parts)[:40000])
