"""Checks the extracted delivery after applying it to the compatible tree."""
import json,zipfile,hashlib,os
from pathlib import Path
import pytest
from updater.engine import manifest,UpdateError
ROOT=Path(__file__).resolve().parents[2]

def test_phase6_release_integrity_when_packaged():
 p=ROOT/'V3_RELEASE.json'
 if not p.exists() or json.loads(p.read_text()).get('phase')!=6:pytest.skip('Run after extracting the final phase 6 patch')
 release=manifest(ROOT)
 for n in release['files']:
  assert not n.endswith(('.ppbackup','.dump','.sqlite','.log','.key'))
  assert not (Path(n).name.startswith('.env') and not n.endswith('.example'))
  assert 'node_modules' not in Path(n).parts and '__pycache__' not in Path(n).parts
 assert release['phase']==6 and 'employee/management.py' in release['files']
