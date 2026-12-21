import tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import credentials as db
from eagle import media,state,retention

class RecordingModes(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);old=db.ROOT;db.ROOT=self.root;self.addCleanup(setattr,db,'ROOT',old)
        for name in ('First','Second'):
            folder=self.root/name;folder.mkdir();state.register(name,folder)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1','cam2':'192.0.2.2','cam3':'192.0.2.3'}})
        self.cfg=state.change({'action':'recording','storage_pool':['First','Second'],'record':['cam1','cam2','cam3'],'recording_modes':{'cam2':'schedule','cam3':'ai'},'schedules':{'cam2':['0'*24]*7}})
    def test_schedule_event_and_continuous(self):
        now=time.time()
        self.assertEqual(state.active_channels(self.cfg,{},now),['cam1'])
        self.cfg['schedules']['cam2'][time.localtime(now).tm_wday]='1'*24
        self.assertEqual(state.active_channels(self.cfg,{'at':now,'triggers':{'cam3':{'ai':now-5}}},now),['cam1','cam2','cam3'])
        self.assertEqual(state.active_channels(self.cfg,{'at':now-12,'triggers':{'cam3':{'ai':now-5}}},now),['cam1','cam2'])
        self.assertEqual(state.worker_channels(self.cfg),['cam3'])
    def test_shared_pool_failover(self):
        m=media.Media(bridge=False);self.addCleanup(m.close)
        prefix,errors=m.storage(self.cfg);self.assertFalse(errors)
        self.assertEqual(prefix['cam1'],prefix['cam2']);self.assertEqual(m.current,'First')
        (self.root/'First'/'.eagle-volume').unlink()
        prefix,errors=m.storage(self.cfg);self.assertFalse(errors)
        self.assertEqual(prefix['cam1'],prefix['cam2']);self.assertEqual(m.current,'Second')
        with self.assertRaises(state.Error):state.unregister('Second')
    def test_cyclic_deletes_only_old_completed_recordings(self):
        from types import SimpleNamespace
        import os
        folder=state.directory('First','video','cam1_main','20261220',create=True)
        old=folder/'1797810000-000000.mp4';old.write_bytes(b'x')
        young=folder/'1797810001-000000.mp4';young.write_bytes(b'x')
        protected=folder/'private.txt';protected.write_bytes(b'x')
        os.utime(old,(time.time()-100,time.time()-100))
        outside=self.root/'secret';outside.write_bytes(b'x');os.utime(outside,(time.time()-100,time.time()-100))
        link=folder/'1797810002-000000.mp4';link.symlink_to(outside)
        with patch.object(retention.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            self.assertEqual(retention.sweep('First',None),1)
        self.assertFalse(old.exists());self.assertTrue(young.exists());self.assertTrue(protected.exists());self.assertTrue(outside.exists())
        self.assertTrue(link.is_symlink())
    def test_bad_schedule_rejected(self):
        with self.assertRaises(state.Error):state.change({'action':'recording','schedules':{'cam2':['1']}})
if __name__=='__main__':unittest.main()
