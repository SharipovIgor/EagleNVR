import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import credentials as db
from eagle import api, deferred as d, identities, state, video_decode


class Deferred(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name)
        service=root/'service'
        disk=root/'disk'
        service.mkdir()
        disk.mkdir()
        self.patch=patch.object(db,'ROOT',service)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        state.register('disk',disk)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.20'}})
        self.t=int(time.time())-120
        self.policy={**state.DEFAULT,'volume':'disk','record':['cam1'],'labels':['car','license_plate']}
        self.parent=dict(event_id='f'*32,label='car',box=(.15,.15,.80,.80),score=90)
        self.found=dict(label='license_plate',score=96,plate='8EGL123',box=(.40,.40,.50,.50))
        self.log=state.directory('disk','events','cam1',create=True)/(api.day(self.t)+'.jsonl')

    def base_event(self):
        self.log.write_text(json.dumps({**self.parent,'at':self.t})+'\n')

    def playback(self):
        return api.playback(dict(camera='cam1',volume='disk',begin=self.t-1,end=self.t+10))['events']

    def write_clip(self):
        dest=state.directory('disk','video','ingest','cam1_main',api.day(self.t),create=True)
        path=dest/f'{self.t}-000000.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=red:s=320x240:r=10',
                        '-t','6','-c:v','libx264','-threads','1','-movflags','frag_keyframe+empty_moov',str(path)],check=True)
        os.utime(path,(self.t+6,self.t+6))
        return path

    def test_base_event_immediate_pending_survives_and_links_same_timestamp_once(self):
        self.base_event()
        self.assertTrue(d.submit(self.policy,'cam1','disk',self.parent,self.t))
        self.assertIsNone(d.ready(self.t+5))
        before=self.playback()
        self.assertEqual([(e['label'],e['recognition_status']) for e in before],[('car','pending')])
        # ready() closes SQLite; a fresh connection after a worker interruption sees the job.
        j=d.ready(self.t+15)
        self.assertEqual(d.ready(self.t+16),j)
        engine=Mock()
        engine.infer.side_effect=lambda _:iter([dict(self.found)])
        with patch.object(d,'sources',return_value=('recorded',)),patch.object(d,'extract',return_value=object()) as extract, \
             patch.object(d.identities,'crop_image',return_value=b'synthetic thumbnail'):
            d.analyze(j,self.policy,lambda _:engine,self.t+75)
        self.assertEqual(extract.call_count,2)
        self.assertEqual(d.ready(self.t+80),None)
        d.finish(j,'matched',self.found,b'extra crop')  # idempotent after restart
        rows=self.playback()
        self.assertEqual(len(rows),2)
        car,plate=rows
        self.assertEqual((car['at'],plate['at']),(self.t,self.t))
        self.assertEqual(car['nearby']['recognition_id'],plate['recognition_id'])
        self.assertEqual(identities.photos(plate['recognition_id']),b'synthetic thumbnail')

    def test_requires_recording_and_expires_missing_evidence_without_opening_a_stream(self):
        self.base_event()
        self.assertFalse(d.submit({**self.policy,'record':[]},'cam1','disk',self.parent,self.t))
        self.assertTrue(d.submit(self.policy,'cam1','disk',self.parent,self.t))
        j=d.ready(self.t+20)
        with patch.object(d,'extract') as extract:
            d.analyze(j,self.policy,Mock(),self.t+20)
            extract.assert_not_called()
        self.assertIsNone(d.ready(self.t+21))
        self.assertIsNone(d.ready(self.t+d.JOB_TTL))
        self.assertEqual(self.playback()[0]['recognition_status'],'no_footage')

    def test_rejects_nearby_but_unrelated_plate_even_if_read_twice(self):
        self.base_event()
        d.submit(self.policy,'cam1','disk',self.parent,self.t)
        j=d.ready(self.t+20)
        engine=Mock()
        engine.infer.side_effect=lambda _:iter([{**self.found,'box':(.83,.84,.88,.89)}])
        with patch.object(d,'sources',return_value=('archive',)),patch.object(d,'extract',return_value=object()):
            d.analyze(j,self.policy,lambda _:engine,self.t+40)
        self.assertEqual([(e['label'],e['recognition_status']) for e in self.playback()],[('car','no_match')])

    def test_real_ffmpeg_reads_frame_from_inactive_mp4(self):
        try:import cv2
        except ImportError:self.skipTest('OpenCV needed for decoding test')
        self.write_clip()
        candidate=d.sources('cam1',['disk'],self.t+2,time.time())
        self.assertIsNotNone(candidate)
        with patch.dict(os.environ,{'EAGLE_VAAPI_DEVICE':''}):
            img=d.extract(candidate,self.t+2)
        self.assertEqual(img.shape,(240,320,3))
        self.assertGreater(img[:,:,2].mean(),150)
        self.assertIsNone(d.sources('cam1',['disk'],self.t+9,time.time()))
        self.assertIsNone(d.sources('cam1',['disk'],self.t+2,self.t+7))

    def test_real_recording_enriches_after_live_source_is_gone(self):
        try:import cv2
        except ImportError:self.skipTest('OpenCV needed for decoding test')
        self.base_event()
        self.write_clip()
        d.submit(self.policy,'cam1','disk',self.parent,self.t)
        self.assertTrue(d.has_pending())
        self.assertEqual(len(self.playback()),1)
        job=d.ready(self.t+55)
        self.assertEqual(d.ready(self.t+56),job)
        engine=Mock(cv=cv2)
        def infer(frame):
            self.assertGreater(frame[:,:,2].mean(),150)
            yield dict(self.found)
        engine.infer.side_effect=infer
        with patch.dict(os.environ,{'EAGLE_VAAPI_DEVICE':''}):
            d.analyze(job,self.policy,lambda _:engine,self.t+60)
        self.assertFalse(d.has_pending())
        before,after=self.playback()
        self.assertEqual(before['nearby']['plate'],after['plate'])
        self.assertEqual(self.t,after['at'])
        self.assertEqual(engine.infer.call_count,2)

    def test_exact_parent_never_leaks_result_to_nearby_event(self):
        rows=[{**self.parent,'at':self.t}, {**self.parent,'event_id':'e'*32,'at':self.t+.5},
              {**self.found,'parent_event_id':self.parent['event_id'],'at':self.t}]
        api.correlate_events(rows)
        self.assertEqual(rows[0]['nearby']['plate'],'8EGL123')
        self.assertNotIn('nearby',rows[1])

    def test_gpu_only_opt_in_with_accessible_render_node(self):
        with patch.dict(os.environ,{'EAGLE_VAAPI_DEVICE':'/tmp/fake'}),patch('os.access',return_value=True):
            self.assertEqual(video_decode.vaapi_args(),[])
        with patch.dict(os.environ,{'EAGLE_VAAPI_DEVICE':'/dev/dri/renderD128'}),patch('os.access',return_value=True):
            self.assertIn('vaapi',video_decode.vaapi_args())
