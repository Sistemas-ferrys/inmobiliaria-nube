"""Offline package verification. Does not connect or send external messages."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from updater.engine import manifest
if __name__=='__main__':
 try:
  release=manifest(Path(__file__).resolve().parents[1]);print(json.dumps({'ok':True,'version':release['version'],'verified_files':len(release['files']),'external_connections':False}))
 except Exception as e:print(json.dumps({'ok':False,'error':str(e)}));raise SystemExit(1)
