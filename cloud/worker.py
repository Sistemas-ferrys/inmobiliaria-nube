import os,time,signal,fcntl
from pathlib import Path
from .server import load_env
from .core import Store
from .runtime import Runtime
from .connections import config

def main():
 load_env();root=Path(os.getenv('DATA_DIR','/data'));root.mkdir(parents=True,exist_ok=True)
 lock=open(root/'worker.lock','w')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:raise SystemExit('Ya existe un worker activo')
 runtime=Runtime(Store(root/'cloud.sqlite'),recover=True)
 from .extensions import recover
 recover(runtime.s)
 cfg=config()
 for sender in cfg.get('senders',[]):runtime.s.add_sender(sender)
 if cfg.get('portal_routes') and runtime.s.setting('portal_routes') is None:runtime.s.configure('portal_routes',cfg['portal_routes'])
 running=True
 def stop(*a):
  nonlocal running;running=False
 signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
 while running:
  try:runtime.run_once()
  except Exception as e:runtime.issue('worker','technical','Revisar servicio: '+str(e)[:250])
  for _ in range(10):
   if not running:break
   time.sleep(1)
if __name__=='__main__':main()
