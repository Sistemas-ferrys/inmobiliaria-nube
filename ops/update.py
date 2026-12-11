"""Update preparation: integrity, consistent verified backup, then migrations.
Railway builds/deploys the selected Git commit; this tool does not contract services
or change domains. Application code rollback never overwrites a newer database.
"""
import json
from .release import verify
from pathlib import Path

def main():
 verify(Path(__file__).resolve().parents[1],runtime=True)
 from deploy.migrate import main as migrate
 migrate()
 print(json.dumps({'ok':True,'next':'Revisar el despliegue y ejecutar comprobaciones posteriores','database_replaced':False}))
if __name__=='__main__':main()
