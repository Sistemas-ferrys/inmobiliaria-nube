"""Generate the PostgreSQL schema from the same source used by migrations."""
import ast,re
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
statements=[]
for name in ('core.py','runtime.py','materials.py'):
    tree=ast.parse((ROOT/'cloud'/name).read_text())
    for node in ast.walk(tree):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute) and node.func.attr=='executescript' and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str):
            for line in node.args[0].value.split(';'):
                line=line.strip()
                if line and not line.upper().startswith('PRAGMA'):statements.append(line)
import sys
sys.path.insert(0,str(ROOT))
from cloud.schema import SCHEMA
statements += [s.strip() for s in SCHEMA.split(';') if s.strip()]
statements=list(dict.fromkeys(statements))
result=[]
for line in statements:
    line=re.sub(r'\bINTEGER PRIMARY KEY\b','BIGSERIAL PRIMARY KEY',line,flags=re.I)
    line=re.sub(r'\bREAL\b','DOUBLE PRECISION',line,flags=re.I)
    result.append(line+';')
target=ROOT/'migrations/001_schema.sql';target.parent.mkdir(exist_ok=True);target.write_text('-- Esquema aditivo PostgreSQL; generado por scripts/export_schema.py\n'+'\n'.join(result)+'\n')
print('Esquema generado:',len(result),'sentencias')
