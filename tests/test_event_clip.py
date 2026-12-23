"""Archive playback must not synthesize event clips."""
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import credentials as db
from eagle import api,state

class ArchiveOriginal(unittest.TestCase):
    def test_retired_preview_route_never_launches_converter(self):
        class Handler:
            path='/api/eagle/event-clip?camera=cam1&at=1750000000&download=1'
            role='admin'
            command='GET'
            def reply(self,payload,status=200):return status,payload
        with patch.object(api.webssh,'origin'),patch.object(api.subprocess,'run') as commands:
            status,info=api.dispatch(Handler(),None)
        self.assertEqual(status,410)
        self.assertIn('original recording',info['error'])
        commands.assert_not_called()

    def test_original_download_keeps_full_file_and_range(self):
        class Handler:
            headers={'Range':'bytes=8-23'}
            wfile=io.BytesIO()
            def send_response(self,n):self.status=n;self.sent={}
            def send_header(self,k,v):self.sent[k]=v
            def end_headers(self):pass
        with tempfile.TemporaryDirectory() as tmp,patch.object(db,'ROOT',Path(tmp)):
            name='cam1';volume='disk'; d=Path(tmp)/'disk';d.mkdir()
            db.save('cameras.json',{'cameras':{name:'192.0.2.20'}})
            state.register(volume,str(d))
            t=int(time.time())-100
            folder=state.directory(volume,'video','ingest','cam1_main',api.day(t),create=True)
            file=f'{t}-000000.mp4';body=bytes(range(80)) * 100
            (folder/file).write_bytes(body)
            q=dict(camera=name,volume=volume,file=file,download='1')
            h=Handler()
            with patch.object(api.subprocess,'run') as commands:
                api.send_clip(h,q)
            self.assertEqual(h.status,206)
            self.assertEqual(h.sent['Content-Range'],f'bytes 8-23/{len(body)}')
            self.assertEqual(h.wfile.getvalue(),body[8:24])
            commands.assert_not_called()

    def test_compatible_audio_probe_is_cached_across_range_requests(self):
        from types import SimpleNamespace
        with tempfile.TemporaryFile() as f:
            f.write(b'contents');f.flush()
            st=os.fstat(f.fileno())
            with patch.object(api,'_audio_checked',api.OrderedDict()),patch.object(
                    api.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=b'aac\n')) as cmd:
                self.assertIsNone(api.browser_clip(f,st))
                self.assertIsNone(api.browser_clip(f,st))
            self.assertEqual(cmd.call_count,1)

    def test_silent_cache_key_separate_and_no_audio_probe(self):
        with tempfile.TemporaryFile() as f:
            f.write(b'contents');f.flush()
            st=os.fstat(f.fileno())
            with patch.object(api,'_playback_cache') as cache,patch.object(api.subprocess,'run') as probe:
                cache.get.return_value=None
                api.browser_clip(f,st,video_only=True)
                probe.assert_not_called()
                soundless=cache.remux.call_args
                self.assertTrue(soundless.kwargs['video_only'])
                cache.get.reset_mock()
                cache.get.return_value=object()
                api.browser_clip(f,st)
                self.assertNotEqual(soundless.args[0],cache.get.call_args.args[0])

    def test_frame_index_probes_only_requested_video_and_sorts_pts(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'clip.mp4';source.write_bytes(b'abcd')
            with patch.object(state,'cameras',return_value={'cam1':1}),patch.object(api,'recording_file',return_value=source),patch.object(api,'browser_clip',return_value=None) as remux,patch.object(api.subprocess,'run',return_value=SimpleNamespace(stdout='0.100\n0.000\n0.041\n0.100\n')) as probe:
                got=api.frame_positions(dict(camera='cam1',volume='SSD',file='1798004077-774755.mp4',sound='off'))
            self.assertEqual(got['positions'],[0,.041,.1])
            self.assertTrue(remux.call_args.kwargs['video_only'])
            self.assertIn('packet=pts_time',probe.call_args.args[0])
            self.assertNotIn('-show_frames',probe.call_args.args[0])

if __name__=='__main__':unittest.main()
