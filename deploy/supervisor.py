"""A supervised child and bounded health listener. No public domain for workers."""
import json,os,signal,subprocess,sys,time,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
MODULES={'worker':'cloud.private_worker','mail':'deploy.mail_worker','hr-sync':'deploy.hr_worker','hr-review':'employee.management_worker'}
def main(kind,port):
 if kind=='worker':os.environ['DEPLOYMENT_ROLE']='trusted-worker';os.environ.setdefault('ENABLE_INTERFACE_READS','true');os.environ.setdefault('V3_ENABLED','true')
 if kind=='mail':os.environ['DEPLOYMENT_ROLE']='railway-mail'
 child=subprocess.Popen([sys.executable,'-m',MODULES[kind]])
 class Health(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_GET(self):
   ok=self.path=='/health' and child.poll() is None
   self.send_response(200 if ok else 503);self.end_headers();self.wfile.write(json.dumps({'ok':ok,'kind':kind,'provider_validation':False}).encode())
 server=ThreadingHTTPServer(('0.0.0.0',port),Health);threading.Thread(target=server.serve_forever,daemon=True).start()
 def stop(*_):child.terminate()
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 status=child.wait();server.shutdown()
 if status:raise SystemExit(status)
if __name__=='__main__':raise SystemExit('Utiliza deploy.launch')
