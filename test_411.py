import json,sys,unittest,types
from pathlib import Path
from unittest.mock import patch
from eagle import session,nas,linux_auth
sys.path.insert(0,str(Path(__file__).parent/'eagle'))
sys.path.insert(0,str(Path(__file__).parent/'host'))
import worker

class NewFeatures(unittest.TestCase):
    def test_logout_revokes(self):
        row=dict(role='admin',enabled=True,revision='1')
        token=session.issue('igor',row,'cap')
        h=types.SimpleNamespace(headers={'Cookie':session.COOKIE+'='+token})
        self.assertEqual(session.get(h,{'igor':row})[0],'igor')
        self.assertEqual(session.host_token(h),'cap')
        self.assertIsNone(session.get(h,{'igor':dict(row,revision='2')}))
        token=session.issue('igor',row)
        h.headers['Cookie']=session.COOKIE+'='+token
        session.revoke(h)
        self.assertIsNone(session.get(h,{'igor':row}))

    def test_linux_password_required(self):
        db={'igor':dict(role='admin',enabled=True,managed=False,revision='')}
        req=dict(action='save',username='igor',role='admin',enabled=True,password='new',current='bad')
        with patch.object(worker,'records',return_value=db),patch.object(worker,'lookup',return_value=types.SimpleNamespace(pw_uid=1000)),patch.object(worker,'pam',return_value=False),patch.object(worker,'run') as call:
            with self.assertRaises(worker.Problem):worker.user('igor',req)
            call.assert_not_called()

    def test_vlan_distinct(self):
        def cmd(args,**kwargs):
            if 'link' in args:return json.dumps([dict(ifname='eth0',ifindex=2,link_type='ether')])
            if 'addr' in args:return json.dumps([dict(ifname='eth0',addr_info=[dict(local='192.168.0.5',prefixlen=24)])])
            return ''
        with patch.object(worker,'run',side_effect=cmd) as call:
            self.assertEqual(worker.vlan(dict(parent='eth0',tag=20,address='192.168.20.1/24'))['interface'],'eth0.20')
            self.assertEqual(worker.vlan(dict(parent='eth0',tag=30,address='192.168.30.1/24'))['interface'],'eth0.30')
            with self.assertRaises(worker.Problem):worker.vlan(dict(parent='eth0',tag=40,address='192.168.0.6/24'))
            self.assertIn('ipv4.never-default',str(call.call_args_list))

    def test_nas_invalid_host(self):
        with self.assertRaises(ValueError):nas.target('-x')
        with self.assertRaises(ValueError):nas.target('127.0.0.1')

if __name__=='__main__':unittest.main()
