import unittest
from unittest.mock import patch

import universal
from eagle import transport


class StreamPolicy(unittest.TestCase):
    def test_native_camera_video_is_never_reencoded_for_ingest(self):
        for profile in ['main','sub']:
            for codec in ['h264','hevc']:
                self.assertEqual(universal.video_encoder(codec,profile),['-c:v','copy'])

    def test_legacy_encoder_always_uses_bounded_vbr_per_profile(self):
        for profile,rate in [('main','2048k'),('sub','256k')]:
            args=universal.video_encoder('mjpeg',profile)
            self.assertEqual(args[args.index('-maxrate')+1],rate)
            self.assertIn('-crf',args)
            self.assertNotIn('-minrate',args)

    def test_local_addresses_follow_mode_without_changing_public_path(self):
        with patch.dict(transport.os.environ,{'EAGLE_MEDIA_MODE':'unified'}):
            self.assertEqual(transport.local_url('cam1_sub'),'rtsp://127.0.0.1:8554/ingest/cam1_sub')
        with patch.dict(transport.os.environ,{'EAGLE_MEDIA_MODE':'legacy'}):
            self.assertEqual(transport.local_url('cam1_sub'),'rtsp://127.0.0.1:18554/cam1_sub')

    def test_idle_channel_waits_for_a_viewer_without_changing_record_or_ai(self):
        from eagle import media,state
        policy={**state.DEFAULT,'record':['cam1'],'detect':['cam2']}
        d=media.private_config(['cam1','cam2','cam3'],policy,{'cam1':'/tmp/test'})['paths']
        self.assertTrue(d['cam1_main']['record'])
        self.assertIn('runOnInit',d['cam1_main'])
        self.assertIn('runOnInit',d['cam2_sub'])
        self.assertNotIn('runOnInit',d['cam3_main'])
        self.assertEqual(d['cam3_main']['runOnDemand'],'python3 bridge.py')
        self.assertFalse(d['cam3_main']['runOnDemandRestart'])
