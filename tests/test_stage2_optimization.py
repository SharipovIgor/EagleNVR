import os, pathlib, tempfile, time, unittest, json
from unittest.mock import patch
import numpy as np
import credentials as db
from eagle import state, media, detection_schedule as motion, signal_health, archive_notice, deferred, video_decode, diagnostics
import universal

class StageTwo(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name)
        self.p=patch.object(db,'ROOT',self.root); self.p.start(); self.addCleanup(self.p.stop)
        db.save('cameras.json',{'cameras':{'cam1':'192.0.2.1','cam2':'192.0.2.2'}})
    def test_masks_only_exclude_selected_motion_and_preserve_periodic_scan(self):
        base=np.full((60,60),40.)
        included=motion.motion_mask(np,[[0,0,50,100]])
        masked=base.copy();masked[10:20,10:20]+=80
        visible=base.copy();visible[10:20,40:50]+=80
        self.assertFalse(motion.motion_regions(np,masked,base,50,included))
        self.assertTrue(motion.motion_regions(np,visible,base,50,included))
        gate=motion.MotionGate(30)
        self.assertTrue(gate.step(0,False)[0]);self.assertFalse(gate.step(1,False)[0]);self.assertTrue(gate.step(25,False)[0])
    def test_mask_validation_and_ai_label_save(self):
        c=state.change({'action':'recording','labels':['person'],'motion_masks':{'cam1':[[10,0,50,100]]}})
        self.assertTrue(c['recognition_configured'])
        self.assertEqual(state.policy()['motion_masks']['cam1'],[[10,0,50,100]])
        with self.assertRaises(state.Error):state.change({'action':'recording','motion_masks':{'cam1':[[0,0,120,80]]}})
    def test_per_camera_motion_sensitivity_fallback_and_validation(self):
        db.save('eagle.json',{'motion_sensitivity':75})
        self.assertEqual(state.motion_sensitivity_for(state.policy(),'cam1'),75)
        c=state.change({'action':'recording','motion_sensitivity_by_camera':{'cam1':90}})
        self.assertEqual(state.motion_sensitivity_for(c,'cam1'),90)
        self.assertEqual(state.motion_sensitivity_for(c,'cam2'),75)
        c=state.change({'action':'recording','motion_sensitivity':40})
        self.assertEqual(state.motion_sensitivity_for(c,'cam1'),90)
        self.assertEqual(state.motion_sensitivity_for(c,'cam2'),40)
        for invalid in ({'cam1':0},{'cam2':101},{'cam1':True},{'cam1':'80'},{'cam9':70},[]):
            with self.assertRaises(state.Error):state.change({'action':'recording','motion_sensitivity_by_camera':invalid})
        c=state.change({'action':'recording','motion_sensitivity_by_camera':{}})
        self.assertEqual(state.motion_sensitivity_for(c,'cam1'),40)
    def test_pause_keeps_preferences_but_no_ingest_ai_record_or_camera_logs(self):
        disk=self.root/'disk';disk.mkdir();state.register('disk',disk)
        db.save('eagle.json',{**state.DEFAULT,'volume':'disk','record':['cam1','cam2'],'detect':['cam1','cam2']})
        c=state.change({'action':'camera-active','camera':'cam2','enabled':False})
        self.assertEqual(c['record'],['cam1','cam2'])
        self.assertEqual(state.worker_channels(c),['cam1'])
        self.assertEqual(state.active_channels(c),['cam1'])
        self.assertEqual(set(media.private_config(['cam1','cam2'],c)['paths']),{'cam1_main','cam1_sub'})
        diagnostics.log('cam2_sub','stream_error','test','warning')
        self.assertEqual(diagnostics.recent('cam2_sub'),[])
        self.assertTrue(state.change({'action':'camera-active','camera':'cam2','enabled':True})['paused']==[])
    def test_signal_alarm_one_transition_and_no_idle_alarm(self):
        g=signal_health.SignalGate(loss=20,recovery=8)
        self.assertEqual(g.update({'cam1':{'main':False}},0),[])
        self.assertEqual(g.update({'cam1':{'main':False}},19),[])
        self.assertEqual(g.update({'cam1':{'main':False}},20),[('cam1','signal_lost','main')])
        self.assertEqual(g.update({'cam1':{'main':False}},30),[])
        self.assertEqual(g.update({'cam1':{'main':True}},31),[])
        self.assertEqual(g.update({'cam1':{'main':True}},39),[('cam1','signal_restored','Expected streams restored')])
        self.assertEqual(g.update({},40),[]);self.assertEqual(g.alarms(),{})
    def test_tamper_requires_texture_baseline_sustained_loss_and_recovery(self):
        g=signal_health.TamperGate(hold=18,recovery=8)
        blank=np.zeros((60,60))
        textured=(np.indices((60,60)).sum(axis=0)%2)*150+30.
        for t in range(20):self.assertIsNone(g.update(np,blank,t))
        for t in range(20,35):self.assertIsNone(g.update(np,textured,t))
        self.assertIsNone(g.update(np,blank,35));self.assertIsNone(g.update(np,blank,52))
        self.assertEqual(g.update(np,blank,53),'lens_obstructed');self.assertIsNone(g.update(np,blank,64))
        self.assertIsNone(g.update(np,textured,65));self.assertEqual(g.update(np,textured,73),'lens_restored')
    def test_native_rtsp_only_verified_compatible_profile_and_private_path(self):
        streams={'main':'rtsp://u:p@192.0.2.1/main','sub':'rtsp://u:p@192.0.2.1/sub'}
        universal.store('cam1',streams,{'main':{'codec_name':'hevc','audio_codec':'pcm_alaw'},'sub':{'codec_name':'mjpeg'}})
        sources=universal.native_sources(state.cameras())
        self.assertEqual(sources,{'cam1_main':streams['main']})
        c={**state.DEFAULT,'record':['cam1']}
        cfg=media.private_config(['cam1','cam2'],c,{'cam1':'/synthetic'},native=sources)
        self.assertEqual(cfg['paths']['cam1_main']['source'],streams['main'])
        self.assertFalse(cfg['paths']['cam1_main']['sourceOnDemand'])
        self.assertTrue(cfg['paths']['cam1_main']['record'])
        self.assertNotIn('runOnInit',cfg['paths']['cam1_main'])
        self.assertEqual(cfg['paths']['cam1_sub']['runOnDemand'],'python3 bridge.py')
        universal.store('cam1',streams) # changed or unverified credentials invalidate cache
        self.assertEqual(universal.native_sources(state.cameras()),{})
    def test_archive_notification_advances_only_matching_pending_retries(self):
        disk=self.root/'disk';disk.mkdir();state.register('disk',disk)
        now=int(time.time());t=now-120
        c={**state.DEFAULT,'volume':'disk','record':['cam1','cam2'],'labels':['car','license_plate']}
        for cam,id in [('cam1','a'*32),('cam2','b'*32)]:
            deferred.submit(c,cam,'disk',dict(label='car',event_id=id,box=[.1,.1,.9,.9]),t)
        with deferred.identities.index() as con:con.execute('update enrichment_jobs set next_try=?',(now+50,))
        self.assertFalse(deferred.has_due(now))
        self.assertTrue(archive_notice.notify('ingest/cam1_main',f'/tmp/{t-10}-000000.mp4',now))
        seen={};deferred.apply_notices(['cam1','cam2'],seen,now)
        self.assertFalse(deferred.has_due(now+4));self.assertTrue(deferred.has_due(now+5))
        self.assertEqual(deferred.ready(now+5).camera,'cam1')
        self.assertFalse(archive_notice.notify('ingest/cam2_sub',f'/tmp/{t}-000000.mp4',now))
    def test_luma_frame_format_opt_in_preserves_default(self):
        with patch.dict(os.environ,{},clear=True):self.assertEqual(video_decode.frame_format(),'rgb24')
        with patch.dict(os.environ,{'EAGLE_AI_FRAME_FORMAT':'yuv420p'}):self.assertEqual(video_decode.frame_format(),'yuv420p')
        raw=bytes([125])*(300*300)+bytes([128])*(300*300//2)
        self.assertEqual(len(raw),video_decode.frame_bytes('yuv420p'))
        self.assertEqual(video_decode.motion_grid(np,raw,'yuv420p').shape,(60,60))
        try:import cv2
        except ImportError:self.skipTest('OpenCV unavailable')
        self.assertEqual(len(video_decode.rgb_bytes(np,raw,'yuv420p')),270000)
