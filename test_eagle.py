"""No live cameras, volumes, user accounts or privileged services are accessed."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import credentials as db
from eagle import api,backup,media,state


class Recorder(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        root=self.base/'nvr'
        root.mkdir()
        self.old=db.ROOT
        db.ROOT=root
        self.addCleanup(setattr,db,'ROOT',self.old)
        self.media=self.base/'nas'
        self.media.mkdir()
        self.phrase='test recovery key 2026'
        db.save('panel-auth.json',dict(username='admin',salt='aa'*16,hash='bb'*64))
        db.save('cameras.json',dict(cameras={'cam1':'192.0.2.15','cam2':'192.0.2.16'}))
        db.save('camera-auth.json',{'192.0.2.15':db.seal('observer','fixture-secret')})
        (root/'mediamtx.yml').write_text('authInternalUsers: [{user: any, ips: [127.0.0.1], permissions: [{action: read}, {action: publish}]}]')
        state.register('NAS',self.media)

    def test_archive_and_migrate(self):
        state.change(dict(action='rtsp',enabled=False,camera='cam2'))
        db.save('panel-settings.json',dict(ntp='time.example'))
        (db.ROOT/'.web-password').write_text('temporary')
        buf=backup.pack(self.phrase)
        self.assertNotIn(b'fixture-secret',buf)
        files,summary=backup.unpack(buf,self.phrase)
        self.assertNotIn('.web-password',files)
        self.assertEqual(summary['cameras'],2)
        db.ROOT=self.base/'replacement'
        backup.restore(files)
        self.assertEqual(db.camera_auth('192.0.2.15'),'observer:fixture-secret')
        self.assertEqual(db.read('panel-settings.json',{})['ntp'],'time.example')
        self.assertEqual(state.volume('NAS'),self.media)
        self.assertEqual(state.policy()['disabled'],['cam2'])
        self.assertEqual((db.ROOT/'camera-vault.key').stat().st_mode&0o777,0o600)

    def test_region_in_encrypted_backup(self):
        import json
        from eagle import regional
        values=regional.settings()
        values.update(region='china',timezone='Asia/Shanghai')
        db.save('regional.json',regional.validate(values))
        blob=backup.pack(self.phrase)
        files,_=backup.unpack(blob,self.phrase)
        self.assertEqual(json.loads(files['regional.json'])['region'],'china')
        self.assertEqual(json.loads(files['regional.json'])['timezone'],'Asia/Shanghai')
        bad=dict(files);bad['regional.json']=json.dumps({**values,'region':'unknown-invalid'}).encode()
        with self.assertRaises(ValueError):backup.inspect_files(bad)

    def test_protected_backup(self):
        blob=backup.pack(self.phrase)
        for buf,phrase in ((blob,'wrong test passphrase'),(blob[:-32],self.phrase)):
            with self.assertRaises(state.Error):backup.unpack(buf,phrase)
        files=backup.catalog()
        files['../foreign']=b'not writable'
        with self.assertRaises(state.Error):backup.restore(files)
        self.assertFalse((self.base/'foreign').exists())

    def test_rollback(self):
        files=backup.catalog()
        files['eagle.json']=b'{"rtsp":false}'
        files['panel-settings.json']=b'{}'
        def write(p,b):
            if p.name=='eagle.json':raise OSError('test')
            state.atomic(p,b)
        with patch.object(backup,'atomic',side_effect=write):
            with self.assertRaises(OSError):backup.restore(files)
        self.assertFalse((db.ROOT/'panel-settings.json').exists())

    def test_scheduled(self):
        status=backup.configure('NAS',6,self.phrase)
        self.assertTrue(status['ok'])
        f=state.directory('NAS','backups')/status['file']
        self.assertEqual(backup.unpack(f.read_bytes(),self.phrase)[1]['cameras'],2)
        self.assertEqual(backup.automatic(),status)

    def test_volume(self):
        with self.assertRaises(state.Error):state.change(dict(action='recording',volume='bogus',record=['cam1']))
        state.change(dict(action='recording',volume='NAS',record=['cam1'],detect=['cam2']))
        (self.media/'.eagle-volume').unlink()
        with self.assertRaises(state.Error):state.directory('NAS','video',create=True)
        self.assertFalse((self.media/'EagleAI').exists())

    def test_per_camera(self):
        for camera,value in [('cam1',False),(None,False),(None,True)]:
            state.change(dict(action='rtsp',camera=camera,enabled=value))
        c=media.public_config(state.cameras(),state.policy(),'x')
        self.assertEqual(set(c['paths']),{'cam2_main','cam2_sub'})
        self.assertEqual(c['authInternalUsers'][0]['permissions'],[dict(action='read')])
        self.assertEqual(c['authInternalUsers'][0]['ips'],['127.0.0.1'])
        self.assertEqual(len(media.private_config(state.cameras(),state.policy())['paths']),4)

    def test_playback(self):
        then=int(time.time())-500
        d=state.directory('NAS','video','cam1_main',api.day(then),create=True)
        name=f'{then}-000000.mp4'
        f=d/name
        f.write_bytes(b't'*3000)
        import os
        os.utime(f,(then+60,then+60))
        q=dict(volume='NAS',camera='cam1',begin=then,end=then+65)
        self.assertEqual(api.playback(q)['clips'][0]['file'],name)
        f.unlink()
        f.symlink_to(db.ROOT/'camera-vault.key')
        self.assertFalse(api.playback(q)['clips'])

    def test_role_enforcement(self):
        for role in ('viewer','operator'):
            h=SimpleNamespace(role=role,path='/api/eagle/settings',command='POST',reply=lambda data,status:status)
            self.assertEqual(api.dispatch(h,None),403)
            h.path='/api/eagle/backup'
            self.assertEqual(api.dispatch(h,None),403)
