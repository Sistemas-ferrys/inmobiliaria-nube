"""F1 receiver only. It never calls Odoo, Asana, Graph, AI or outbound delivery."""
import os,time,signal,fcntl
from pathlib import Path
from .core import Store
from .runtime import Runtime
from .connections import config
from .deployment import validate_environment,validate_connections,forbidden
from .vault import read

def main():
    validate_environment();cfg=config();validate_connections(cfg)
    if any(v and forbidden(k) for k,v in read().items()):raise SystemExit('Bóveda de nube contiene credenciales privadas')
    root=Path(os.getenv('DATA_DIR','/data'));root.mkdir(parents=True,exist_ok=True)
    lock=open(root/'receiver.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    runtime=Runtime(Store(root/'cloud.sqlite'))
    if os.getenv('APP_SCHEMA_MANAGED')!='true':
        for sender in cfg.get('senders',[]):runtime.s.add_sender(sender)
    active=True
    def stop(*_):
        nonlocal active;active=False
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    from .mailbox import poll
    from .mail_inbox import drain
    while active:
        for account in cfg.get('inboxes',[]):
            if not runtime.eligible('imap:'+account['id']):continue
            try:poll(runtime,account)
            except Exception as error:
                runtime.backoff('imap:'+account['id']);runtime.issue('imap:'+account['id'],'technical','Recepción pendiente: '+type(error).__name__)
        drain(runtime)
        for _ in range(60):
            if not active:break
            time.sleep(1)
if __name__=='__main__':main()
