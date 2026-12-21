import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import credentials
import webssh
from updates import releases

class ReleaseOptions(unittest.TestCase):
    def test_semver_stable_and_test_sorted_numerically(self):
        rows=[dict(draft=False,prerelease='-' in t,tag_name=t) for t in
              ['v1.2.0-dev.9','v1.2.0-dev.10','v1.1.0','v1.0.1','v1.0.0']]
        rows += [dict(draft=True,prerelease=False,tag_name='v100.0.0'),
                 dict(draft=False,prerelease=False,tag_name='../bad'),
                 dict(draft=False,prerelease=True,tag_name='v100.0.0')]
        out=releases.candidates(rows,'v1.0.0-dev.6')
        self.assertEqual(out['test']['tag'],'v1.2.0-dev.10')
        self.assertEqual(out['stable']['tag'],'v1.1.0')
        self.assertTrue(out['stable']['url'].startswith('https://github.com/SharipovIgor/EagleNVR/releases/tag/'))
        self.assertEqual(releases.candidates(rows,'v2.0.0'),{})

    def test_failure_preserves_cached_result_and_rate_limits_refresh(self):
        with patch.object(releases,'_cache',{}), patch.object(releases,'fetch',side_effect=OSError('offline')) as fetch:
            releases.refresh(); releases.refresh()
            self.assertTrue(releases.snapshot()['error'])
            self.assertEqual(fetch.call_count,1)

    def test_only_admin_and_valid_origin_can_request_status(self):
        u={'alice':{'role':'admin','enabled':True}}
        h=SimpleNamespace(role='viewer',user='alice',command='GET',web_identity=None,reply=lambda v,status=200:(v,status))
        self.assertEqual(releases.api(h,None,lambda:u)[1],403)
        h.role='admin'; h.web_identity=webssh.identity('alice',u['alice'])
        with patch.object(webssh,'origin',side_effect=webssh.Problem('bad')):
            self.assertEqual(releases.api(h,None,lambda:u)[1],403)
        with patch.object(webssh,'origin',return_value='https://test.local'):
            self.assertEqual(releases.api(h,None,lambda:u)[0]['current'],releases.VERSION.read_text().strip())

class PersonalWebSSH(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from cryptography.hazmat.primitives import serialization as ser
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        pub=Path(self.tmp.name)/'host.pub'
        pub.write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH))
        self.users={u:dict(linux=True,enabled=True,role='operator') for u in ('alice','bob')}
        ctxs=[patch.object(credentials,'ROOT',Path(self.tmp.name)),patch.object(webssh,'LOCAL_PUB',pub),
              patch.object(webssh,'origin',return_value='https://test.local'),
              patch.object(webssh.pwd,'getpwnam',side_effect=lambda u:SimpleNamespace(pw_uid={'alice':1001,'bob':1002}[u],pw_shell='/bin/bash')),
              patch.object(webssh,'_tickets',{}),patch.object(webssh,'_active',{})]
        for ctx in ctxs:
            ctx.start(); self.addCleanup(ctx.stop)
        self.lock=threading.Lock()
    def call(self,user,path,data=None):
        h=SimpleNamespace(user=user,connection=SimpleNamespace(getsockname=lambda:('127.0.0.1',8443)),
                          client_address=('127.0.0.1',50000),reply=lambda v,status=200:(v,status))
        return webssh.api(h,'/api/webssh/'+path,data,lambda:self.users,self.lock)
    def create(self,user):
        state,code=self.call(user,'info');self.assertEqual(code,200)
        fresh,code=self.call(user,'key',dict(action='generate',target_id=state['target_id']));self.assertEqual(code,200)
        return fresh
    def test_personal_key_persists_and_ticket_requires_matching_user_and_target(self):
        a=self.create('alice');b=self.create('bob')
        self.assertEqual(a['targets'][0]['user'],'alice')
        self.assertEqual(b['targets'][0]['user'],'bob')
        self.assertNotEqual(a['key'],b['key'])
        self.assertEqual(a['key'],self.create('alice')['key'])
        self.assertNotIn('encrypted',a)
        self.assertEqual((Path(self.tmp.name)/webssh.KEYS).stat().st_mode&0o777,0o600)
        self.assertEqual(self.call('alice','ticket',dict(mode='password',target_id=a['target_id']))[1],400)
        self.assertEqual(self.call('alice','ticket',dict(mode='key',target_id=b['target_id']))[1],400)
        t,code=self.call('alice','ticket',dict(mode='key',target_id=a['target_id']));self.assertEqual(code,200)
        with self.assertRaises(webssh.Problem):
            webssh.claim(t['ticket'],'127.0.0.1','https://test.local','bob')
    def test_revoke_and_linux_role_removal_disable_access(self):
        a=self.create('alice')
        t,_=self.call('alice','ticket',dict(mode='key',target_id=a['target_id']))
        self.assertEqual(self.call('alice','key',dict(action='revoke'))[1],200)
        with self.assertRaises(webssh.Problem):
            webssh.claim(t['ticket'],'127.0.0.1','https://test.local','alice')
        self.assertNotEqual(a['key'],self.create('alice')['key'])
        self.users['alice']['enabled']=False
        self.assertEqual(self.call('alice','info')[1],403)

class ReleaseHTTPS(unittest.TestCase):
    def test_real_https_api_requires_admin_and_serves_update_state(self):
        import base64
        import http.client
        import ssl
        import subprocess
        import web
        with tempfile.TemporaryDirectory() as td, patch.object(web,'ROOT',Path(td)), patch.object(credentials,'ROOT',Path(td)):
            cert=Path(td)/'cert.pem'; key=Path(td)/'key.pem'
            subprocess.run(['/usr/bin/openssl','req','-x509','-nodes','-newkey','ed25519','-days','1',
                            '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost',
                            '-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
            web.set_panel('admin','long-test-only-password')
            server=web.ThreadingHTTPServer(('127.0.0.1',0),web.Handler)
            sslctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);sslctx.load_cert_chain(cert,key)
            server.socket=sslctx.wrap_socket(server.socket,server_side=True)
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def get(auth=False):
                h=http.client.HTTPSConnection('localhost',server.server_port,
                    context=ssl.create_default_context(cafile=str(cert)),timeout=3)
                try:
                    headers={}
                    if auth:
                        headers['Authorization']='Basic '+base64.b64encode(b'admin:long-test-only-password').decode()
                    h.request('GET','/api/updates/eagle',headers=headers)
                    r=h.getresponse();return r.status,r.read()
                finally:h.close()
            try:
                self.assertEqual(get()[0],401)
                status,body=get(True);self.assertEqual(status,200)
                self.assertEqual(__import__('json').loads(body)['current'],releases.VERSION.read_text().strip())
            finally:
                server.shutdown();server.server_close();t.join()

if __name__=='__main__': unittest.main()
