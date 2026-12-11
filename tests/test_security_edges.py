"""Adversarial HTTP/authorization tests. All addresses and users are synthetic."""
import io
import json
import os
import socket
import unittest
from unittest.mock import Mock,patch
from urllib.error import HTTPError
from cloud import safe_http
from cloud.safe_http import Result
import tests_support
from cloud.app import app,auth,store


def resolution(ip):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443))]


class EgressTests(unittest.TestCase):
    def test_metadata_loopback_linklocal_and_mapped_addresses_are_rejected(self):
        for ip in ('127.0.0.1','169.254.169.254','10.0.0.1','100.100.100.200','::1','fd00::1','::ffff:127.0.0.1'):
            with self.subTest(ip=ip),patch('cloud.safe_http.socket.getaddrinfo',return_value=resolution(ip)):
                with self.assertRaises(ValueError):safe_http.target('https://odoo.example.test/',{'odoo.example.test'})
    def test_mixed_public_private_resolution_is_not_accepted(self):
        with patch('cloud.safe_http.socket.getaddrinfo',return_value=resolution('93.184.216.34')+resolution('10.0.0.1')):
            with self.assertRaises(ValueError):safe_http.target('https://odoo.example.test/',{'odoo.example.test'})
    def test_unknown_host_userinfo_port_and_scheme_are_rejected_before_dns(self):
        with patch('cloud.safe_http.socket.getaddrinfo') as dns:
            for url in ('https://evil.example.test/','https://user:secret@odoo.example.test/','https://odoo.example.test:8443/','http://odoo.example.test/','https://odoo.example.test/#fragment','https://odoo.example.test/%0a\n'):
                with self.subTest(url=url),self.assertRaises(ValueError):safe_http.target(url,{'odoo.example.test'})
            dns.assert_not_called()
    def test_connection_uses_pinned_literal_and_original_tls_hostname(self):
        context=Mock();context.verify_mode=2;context.check_hostname=True
        connection=safe_http.PinnedHTTPSConnection('odoo.example.test',['93.184.216.34'],context=context,timeout=4)
        with patch('cloud.safe_http.socket.create_connection',return_value=Mock()) as connect,patch('cloud.safe_http.socket.getaddrinfo') as dns:
            connection.connect();self.assertEqual(connect.call_args.args[0],('93.184.216.34',443));dns.assert_not_called()
            self.assertEqual(context.wrap_socket.call_args.kwargs['server_hostname'],'odoo.example.test')
    def test_redirect_is_returned_without_following_and_proxies_are_disabled(self):
        fake=Mock();fake.open.side_effect=HTTPError('hidden',302,'redirect',{'Location':'https://169.254.169.254/'},None)
        with patch('cloud.safe_http.target',return_value=('odoo.example.test',['93.184.216.34'])),patch('cloud.safe_http.build_opener',return_value=fake) as opener:
            result=safe_http.request_bytes('https://odoo.example.test/',hosts={'odoo.example.test'})
            self.assertEqual(result.status,302);self.assertEqual(fake.open.call_count,1)
            self.assertEqual(opener.call_args.args[0].proxies,{})
            self.assertIsNone(opener.call_args.args[2].redirect_request(None,None,None,None,None,None))
    def test_response_is_bounded_before_json_parsing(self):
        response=Mock();response.headers={};response.status=200;response.read.return_value=b'x'*101
        response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
        opener=Mock();opener.open.return_value=response
        with patch('cloud.safe_http.target',return_value=('odoo.example.test',['93.184.216.34'])),patch('cloud.safe_http.build_opener',return_value=opener):
            with self.assertRaises(ValueError):safe_http.request_bytes('https://odoo.example.test/',hosts={'odoo.example.test'},max_bytes=100)
            response.read.assert_called_once_with(101)
    def test_graph_redirect_does_not_receive_bearer_or_follow_redirects(self):
        from cloud import graph
        metadata={'name':'public.pdf','file':{},'size':4};metadata['file']={'mimeType':'application/pdf'}
        with patch.object(graph,'call',return_value=metadata),patch.object(graph,'access',return_value='fake-bearer'),patch.object(graph,'request_bytes',side_effect=[Result(302,{'Location':'https://files.sharepoint.com/signed'},b''),Result(200,{},b'%PDF')]) as request:
            self.assertEqual(graph.download('fake-item')[1],b'%PDF')
            second=request.call_args_list[1]
            self.assertNotIn('headers',second.kwargs);self.assertEqual(second.kwargs['max_bytes'],15_000_000)
    def test_graph_download_url_cannot_redirect_to_arbitrary_host(self):
        with patch('cloud.safe_http.socket.getaddrinfo') as dns:
            with self.assertRaises(ValueError):safe_http.target('https://files.sharepoint.com.evil.test/signed',suffixes=('.sharepoint.com',))
            dns.assert_not_called()
    def test_json_peer_must_supply_json_mime_and_valid_json(self):
        self.assertEqual(safe_http.json_body(Result(200,{'Content-Type':'application/json; charset=utf-8'},b'{"ok":true}')),{'ok':True})
        for headers,body in [({'Content-Type':'text/html'},b'{"ok":true}'),({'Content-Type':'application/json'},b'<html>bad</html>')]:
            with self.assertRaises(ValueError):safe_http.json_body(Result(200,headers,body))
    def test_asana_uses_allowlisted_adapter(self):
        from cloud.asana_followup import Asana
        with patch('cloud.asana_followup.json_request',return_value={'data':{'gid':'fictitious'}}) as call:
            self.assertEqual(Asana('fictitious-secret').call('/users/me')['gid'],'fictitious')
            self.assertEqual(call.call_args.kwargs['hosts'],{'app.asana.com'})
    def test_community_attachments_use_bounded_multipart_without_network_client(self):
        from cloud import community_api
        result=Result(200,{'Content-Type':'application/json'},b'{"ok":true,"result":{"message_id":1}}')
        with patch.object(community_api,'secret',return_value='12345:'+'fictitious-token-for-tests-only'),patch.object(community_api,'request_bytes',return_value=result) as call:
            community_api.telegram('sendPhoto','TEST_TOKEN',{'chat_id':'fictitious'},('photo.png',b'fictitious-image','image/png'))
            self.assertIn(b'name="photo"',call.call_args.args[1]);self.assertEqual(call.call_args.kwargs['hosts'],{'api.telegram.org'})
            self.assertEqual(call.call_args.kwargs['max_request_bytes'],20_000_000)


class AuthHardeningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name,role in [('sec-editor','editor'),('sec-approver','approver')]:
            auth.save({'username':name,'role':role,'companies':[24],'password':'synthetic-password-2026'})
        with store.db() as c:
            c.execute("INSERT OR IGNORE INTO assets VALUES('sec-asset',24,98,'SYNTHETIC','{}',1,'2026-11-13T00:00:00+00:00','draft')")
            c.execute("INSERT OR IGNORE INTO documents VALUES('sec-doc',24,'sec-asset','synthetic.pdf','hash','synthetic','{}','draft','2026-11-13T00:00:00+00:00')")
    def client(self,user):
        client=app.test_client()
        response=client.post('/session/login',json={'username':user,'password':'synthetic-password-2026'},headers={'X-Panel-Request':'1'})
        self.assertEqual(response.status_code,200);return client
    def validation(self,client,kind,identifier):
        fields=('precio','ubicacion','superficie','condiciones','honorarios')
        return client.post('/api/manage/'+kind+'/validate',json={'id':identifier,'facts':{key:None for key in fields},'checks':{key:True for key in fields}},headers={'X-Panel-Request':'1'})
    def test_editor_cannot_approve_public_property_or_document_facts(self):
        client=self.client('sec-editor')
        for kind,identifier in [('assets','sec-asset'),('documents','sec-doc')]:
            self.assertEqual(self.validation(client,kind,identifier).status_code,403)
    def test_approver_can_review_known_company_facts(self):
        client=self.client('sec-approver')
        self.assertEqual(self.validation(client,'assets','sec-asset').status_code,200)
        self.assertEqual(self.validation(client,'documents','sec-doc').status_code,200)
    def test_password_change_invalidates_existing_session(self):
        user={'username':'sec-password','role':'viewer','companies':[24],'password':'synthetic-password-2026'}
        auth.save(user);client=self.client(user['username']);self.assertEqual(client.get('/api/me').status_code,200)
        auth.save({**user,'password':'changed-synthetic-password-2026'})
        self.assertEqual(client.get('/api/me').status_code,401)
    def test_company_or_role_change_invalidates_existing_session(self):
        user={'username':'sec-scope','role':'viewer','companies':[24],'password':'synthetic-password-2026'}
        auth.save(user);client=self.client(user['username'])
        auth.save({**user,'companies':[26],'password':''})
        self.assertEqual(client.get('/api/me').status_code,401)
    def test_reenabled_account_does_not_resurrect_revoked_cookie(self):
        user={'username':'sec-reenabled','role':'viewer','companies':[24],'password':'synthetic-password-2026'}
        auth.save(user);client=self.client(user['username'])
        auth.save({**user,'enabled':False,'password':''});auth.save({**user,'enabled':True,'password':''})
        self.assertEqual(client.get('/api/me').status_code,401)


if __name__=='__main__':unittest.main()
