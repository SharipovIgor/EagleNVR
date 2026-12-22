import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import credentials as db
from eagle import ai, state, trajectory as tr

class TrajectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);self.service=root/'service';self.disk=root/'disk'
        self.service.mkdir();self.disk.mkdir()
        p=patch.object(db,'ROOT',self.service);p.start();self.addCleanup(p.stop)
        state.register('data',self.disk)
        self.cfg={**state.DEFAULT,'volume':'data','storage_pool':['data']}
        self.now=float(int(time.time()))-10
        self.ev='a'*32
        self.visible={'person'}
    def setup_track(self,now=None):
        t=self.now if now is None else now
        tracker=ai.ObjectTracker()
        obj=dict(label='person',score=88,box=[.1,.2,.3,.4])
        new=tracker.update('cam1',[obj],t)
        k=new[0]['track_id'];tr.bind(tracker.tracks['cam1'][k],'data',self.ev,t)
        return tracker,k,obj
    def read(self,begin,end,event_at=None):
        return tr.read('cam1','data',self.ev,event_at if event_at is not None else self.now,begin,end)['samples']
    def folder(self,t=None):
        return self.disk/'EagleAI'/'events'/'cam1'/'tracks'/tr._day(self.now if t is None else t)
    def test_cadence_tracking_samples_only_actual_inference(self):
        tracker,k,obj=self.setup_track()
        self.assertEqual(tr.capture('cam1',tracker.tracks['cam1'],self.now,self.visible,self.cfg),1)
        obj2=dict(obj,box=[.11,.21,.31,.41],score=92)
        self.assertEqual(tracker.update('cam1',[obj2],self.now+.5),[])
        self.assertEqual(tr.capture('cam1',tracker.tracks['cam1'],self.now+.5,self.visible,self.cfg),0)
        self.assertEqual(tracker.update('cam1',[],self.now+1.2),[])
        self.assertEqual(tr.capture('cam1',tracker.tracks['cam1'],self.now+1.2,self.visible,self.cfg),0)
        self.assertEqual(tracker.update('cam1',[obj2],self.now+2),[])
        self.assertEqual(tr.capture('cam1',tracker.tracks['cam1'],self.now+2,self.visible,self.cfg),1)
        result=self.read(self.now,self.now+2)
        self.assertEqual([r['at'] for r in result],[self.now,self.now+2])
        self.assertEqual(result[1]['box'],obj2['box'])
        self.assertEqual(result[1]['score'],92)
        self.assertEqual(self.read(self.now+1,self.now+1.99),[])
        self.assertEqual(self.read(self.now+2,self.now+2),result[1:])
        self.assertEqual((self.folder()/(self.ev+'.jsonl')).stat().st_mode&0o777,0o600)
    def test_bound_normalized_id_and_time_window(self):
        t,k,o=self.setup_track()
        t.tracks['cam1'][k]['box']=[-.2,.1,1.2,.9]
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,self.cfg),1)
        self.assertEqual(self.read(self.now,self.now)[0]['box'],[0,.1,1,.9])
        for args in [('cam1','data','../escape',self.now,self.now,self.now),('../cam','data',self.ev,self.now,self.now,self.now),('cam1','../volume',self.ev,self.now,self.now,self.now),('cam1','data',self.ev,self.now,self.now,self.now+1200.1)]:
            with self.assertRaises(state.Error):tr.read(*args)
    def test_paused_hidden_and_volume_switch_no_samples(self):
        t,k,o=self.setup_track()
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,{'car'},self.cfg),0)
        self.assertFalse(self.folder().exists())
        with patch.object(state,'policy',return_value={'paused':['cam1']}):
            self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,self.cfg),0)
        self.assertFalse(self.folder().exists())
        other=self.disk.parent/'other';other.mkdir();state.register('other',other)
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,{**self.cfg,'volume':'other','storage_pool':['other']}),0)
        self.assertTrue(t.tracks['cam1'][k]['trajectory']['closed'])
    def test_deleted_marker_prevents_recreation(self):
        t,k,o=self.setup_track()
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,self.cfg),1)
        self.assertTrue((self.folder()/(self.ev+'.jsonl')).exists())
        tr.remove('cam1','data',self.ev,self.now)
        self.assertFalse((self.folder()/(self.ev+'.jsonl')).exists())
        self.assertTrue((self.folder()/(self.ev+'.deleted')).is_file())
        t.update('cam1',[o],self.now+1)
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now+1,self.visible,self.cfg),0)
        self.assertTrue(t.tracks['cam1'][k]['trajectory']['closed'])
        self.assertEqual(self.read(self.now,self.now+1),[])
    def test_cap_and_symlink_never_overwritten(self):
        t,k,o=self.setup_track()
        with patch.object(tr,'MAX_BYTES',1):
            self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,self.cfg),0)
        self.assertTrue(t.tracks['cam1'][k]['trajectory']['closed'])
        (self.folder()/(self.ev+'.jsonl')).unlink()
        external=self.disk/'not-a-track';external.write_text('preserve')
        (self.folder()/(self.ev+'.jsonl')).symlink_to(external)
        t,k,o=self.setup_track()
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],self.now,self.visible,self.cfg),0)
        self.assertEqual(external.read_text(),'preserve')
    def test_prune_only_own_files_and_marker_retention(self):
        old=self.now-2*86400
        t,k,o=self.setup_track(old)
        self.assertEqual(tr.capture('cam1',t.tracks['cam1'],old,self.visible,self.cfg),1)
        marker='b'*32
        tr.remove('cam1','data',marker,old)
        folder=self.folder(old)
        unrelated=folder/'notes.txt';unrelated.write_text('preserve')
        external=self.disk/'not-track';external.write_text('preserve')
        (folder/('c'*32+'.jsonl')).symlink_to(external)
        self.assertEqual(tr.prune('data',1,self.now),2)
        self.assertFalse((folder/(self.ev+'.jsonl')).exists())
        self.assertFalse((folder/(marker+'.deleted')).exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(external.read_text(),'preserve')
        self.assertTrue((folder/('c'*32+'.jsonl')).is_symlink())

if __name__=='__main__':unittest.main()
