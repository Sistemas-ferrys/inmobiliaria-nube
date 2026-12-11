from unittest.mock import patch
from flask import Flask
from deploy.public_assets import permitted,internal_request

def test_internal_asset_secret_never_authorizes_admin_paths():
 app=Flask(__name__);key='synthetic-internal-asset-secret-1234567'
 with patch.dict('os.environ',{'PUBLIC_ASSET_SECRET':key}):
  for path,allowed in [('/d/public-slug',True),('/media/approved-image.png',True),('/f/randomtoken',True),('/api/settings',False),('/session/login',False),('/d/../api',False),('/dossier.css',True)]:
   assert permitted(path)==allowed
   with app.test_request_context(path,headers={'X-Inmo-Asset-Secret':key}):assert internal_request()==allowed
  with app.test_request_context('/d/public-slug',headers={'X-Inmo-Asset-Secret':'wrong'}):assert not internal_request()
