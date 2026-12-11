"""Private maintenance shell and optional daily verified encrypted database copy.
No command execution/filesystem API is exposed by this health listener.
"""
import os,json,time,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
STATE={'automatic_backups':'disabled'}
def scheduled_backup():
 from ops.backup import create
 while True:
  if os.getenv('AUTOMATIC_BACKUP_AUTHORIZED','false')=='true':
   try:
    result=create();STATE.update(automatic_backups='verified_database_copy',last_backup_at=int(time.time()));print(json.dumps({'backup':'verified','sha256':result['sha256']}),flush=True)
   except Exception as e:STATE.update(automatic_backups='review');print(json.dumps({'backup':'failed','error_type':type(e).__name__}),flush=True)
  time.sleep(86400)
def main():
 threading.Thread(target=scheduled_backup,daemon=True).start()
 class Health(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_GET(self):
   ok=self.path=='/health';self.send_response(200 if ok else 404);self.end_headers();self.wfile.write(json.dumps({'ok':ok,'kind':'private-maintenance',**STATE}).encode())
 ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Health).serve_forever()
if __name__=='__main__':main()
