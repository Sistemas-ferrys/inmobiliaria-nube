import json,os,signal,time
from pathlib import Path
from cloud.core import Store
from cloud.runtime import Runtime
from cloud.connections import config

def main():
 root=Path(os.environ['DATA_DIR']);root.mkdir(parents=True,exist_ok=True);runtime=Runtime(Store(root/'cloud.sqlite'));active=True;gmail={}
 def stop(*_):
  nonlocal active;active=False
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 while active:
  if os.getenv('MAIL_READ_AUTHORIZED','false')=='true' and os.getenv('SIMULATION_MODE')=='false':
   for account in config().get('inboxes',[]):
    if account.get('enabled',True) is False:continue
    try:
     if account.get('provider')=='gmail':
      from cloud.gmail_api import Gmail
      client=gmail.setdefault(account['id'],Gmail(account));client.verify();client.poll(runtime)
     else:
      from cloud.mailbox import poll
      poll(runtime,account)
    except Exception as e:runtime.issue('mail:'+account['id'],'technical','Lectura pendiente: '+type(e).__name__)
  for _ in range(60):
   if not active:break
   time.sleep(1)
if __name__=='__main__':main()
