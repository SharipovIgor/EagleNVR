import json
from pathlib import Path
import shutil
import subprocess
import tempfile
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
        self.assertIn('runOnDemand',d['cam1_sub'])
        self.assertIn('runOnInit',d['cam2_sub'])
        self.assertIn('runOnDemand',d['cam2_main'])
        self.assertNotIn('runOnInit',d['cam3_main'])
        self.assertEqual(d['cam3_main']['runOnDemand'],'python3 bridge.py')
        self.assertFalse(d['cam3_main']['runOnDemandRestart'])

    def test_event_recording_main_stays_warm_before_first_trigger(self):
        from eagle import media,state
        cfg={**state.DEFAULT,'record':['cam1','cam2'],'recording_modes':{'cam1':'ai','cam2':'schedule'}}
        selected={**cfg,'record':[], 'detect':state.worker_channels(cfg)}
        paths=media.private_config(['cam1','cam2'],selected,warm_main=media.event_record_sources(cfg))['paths']
        self.assertIn('runOnInit',paths['cam1_main'])
        self.assertIn('runOnInit',paths['cam1_sub'])
        self.assertNotIn('recordPath',paths['cam1_main'])
        self.assertIn('runOnDemand',paths['cam2_main'])

    def test_native_aac_is_copied_and_g711_keeps_archive_fallback(self):
        for mode in ('main','sub'):
            args=universal.stream_command('rtsp://source','rtsp://destination',
                                           {'codec_name':'h264','audio_codec':'aac'},mode)
            self.assertEqual(args[args.index('-c:a')+1],'copy')
            self.assertIn('0:a:0?',args)
        self.assertEqual(universal.audio_encoder('pcm_alaw'),['-c:a','aac','-profile:a','aac_low','-b:a','48k'])
        self.assertIn('aac',universal.audio_encoder(None))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg/FFprobe required')
    def test_native_aac_file_remux_preserves_packet_payload(self):
        def hashes(path):
            command=['ffprobe','-v','error','-select_streams','a:0',
                     '-show_entries','stream=codec_name:packet=data_hash',
                     '-show_packets','-show_data_hash','sha256','-of','json',str(path)]
            result=json.loads(subprocess.check_output(command,timeout=8))
            self.assertEqual(result['streams'][0]['codec_name'],'aac')
            return [p['data_hash'] for p in result['packets']]
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'native.mp4'
            dst=Path(d)/'remuxed.mp4'
            base=['ffmpeg','-nostdin','-v','error']
            subprocess.run([*base,'-f','lavfi','-i','sine=frequency=420:sample_rate=48000',
                            '-t','1','-c:a','aac',str(src)],check=True,timeout=8)
            subprocess.run([*base,'-i',str(src),*universal.audio_encoder('aac'),str(dst)],
                           check=True,timeout=8)
            original=hashes(src)
            self.assertGreater(len(original),20)
            self.assertEqual(original,hashes(dst))
