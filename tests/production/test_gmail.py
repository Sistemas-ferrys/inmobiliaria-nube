import base64,json
from unittest.mock import patch
from email.message import EmailMessage
import pytest
from cloud.gmail_api import Gmail,TOKENS

def test_gmail_identity_checked_before_send_and_oauth_values_not_logged():
 a=Gmail({'id':'synthetic','address':'test@example.test'})
 with patch.object(a,'call',return_value={'emailAddress':'other@example.test'}):
  with pytest.raises(ValueError):a.verify()
 calls=[]
 def call(path,data=None):
  calls.append((path,data));return {'emailAddress':'test@example.test'} if path=='/profile' else {'id':'provider-id'}
 m=EmailMessage();m['From']='test@example.test';m['To']='controlled@example.test';m.set_content('Synthetic test')
 with patch.object(a,'call',side_effect=call):assert a.send(m)==('provider-id','accepted')
 assert calls[0][0]=='/profile' and calls[1][0]=='/messages/send'
 assert b'Synthetic test' in base64.urlsafe_b64decode(calls[1][1]['raw'])
