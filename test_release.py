import io
import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import credentials as db
import web
import security_center
import system_network as net
from eagle import api

class Release(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj in (db,web):
            p=patch.object(obj,'ROOT',Path(tmp.name))
            p.start()
            self.addCleanup(p.stop)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1'}})

    def test_bootstrap(self):
        web.init_panel()
        self.assertTrue(web.setup_pending())
        self.assertFalse(web.valid_user('admin',''))
        self.assertEqual((db.ROOT/'.setup-code').stat().st_mode & 0o777,0o600)
        web.validate_credentials('admin','tiny',True)
        with self.assertRaises(ValueError):web.validate_credentials('admin','',True)

    def test_old_password(self):
        web.set_panel('admin','fake')
        row=dict(action='save',username='guest',role='viewer',enabled=True,password='abcd')
        web.update_user('admin',row)
        with self.assertRaises(ValueError):web.update_user('admin',dict(row,password='xyz'))
        self.assertTrue(web.valid_user('guest','abcd'))
        web.update_user('admin',dict(row,current='abcd',password='xyz'))
        self.assertTrue(web.valid_user('guest','xyz'))

    def test_separate_tags(self):
        cards=[dict(name='eth0.20',parent='eth0',vlan=20,addresses=[dict(ip='192.168.20.1',prefix=24)]),
               dict(name='eth0.30',parent='eth0',vlan=30,addresses=[dict(ip='192.168.30.1',prefix=24)])]
        with patch.object(net,'system_network',return_value=dict(interfaces=cards)),patch.object(net,'run_json',return_value=[dict(dev='eth0.20')]):
            net.set_roles(dict(camera='eth0.20@192.168.20.1',output='eth0.30@192.168.30.1'))
            self.assertEqual(str(net.camera_net()),'192.168.20.0/24')
            cards[0].update(camera=True,output=False,default=False)
            cards[1].update(camera=False,output=True,default=True)
            req=dict(first='192.168.20.30',last='192.168.20.40',device='eth0.20')
            self.assertIn('interface=eth0.20',net.dhcp_plan(req,[]))
            with self.assertRaises(ValueError):net.dhcp_plan(dict(req,device='eth0.30'),[])
            with self.assertRaises(ValueError):net.dhcp_plan(req,['192.168.20.35'])
            with self.assertRaises(ValueError):net.set_roles(dict(camera='eth0.20@192.168.20.1',output='eth0.20@192.168.20.1'))

    def test_cve_feed(self):
        obj={'linux':{'CVE-2020-0001':{'description':'x'*150000},'CVE-2020-0002':{}}}
        self.assertEqual(len(list(security_center.records(io.BytesIO(json.dumps(obj).encode())))),3)

    def test_osd(self):
        entry=dict(camera='cam1',name=True,clock=True,position='left',title='Front')
        self.assertEqual(api.overlay(entry)['cam1']['title'],'Front')
        with self.assertRaises(ValueError):api.overlay(dict(entry,camera='cam2'))

    def test_protected_disk(self):
        with patch.object(api,'local_disks',return_value=[dict(key='a',blocked=True)]):
            with self.assertRaises(ValueError):api.mount_device(dict(key='a'))

    def test_no_gpt_key(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':''}):
            with self.assertRaises(ValueError):api.gpt_summary({})
