"""Synthetic RTSP fixture. Never connects to a camera or to the live recorder."""
import contextlib
import pathlib
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import yaml
from eagle import media, state

ROOT=pathlib.Path(__file__).resolve().parents[1]
ORIGINAL={'rtspAddress': ':8554', 'authInternalUsers': [
    {'user': 'any', 'ips':['127.0.0.2/32'], 'permissions':[{'action':'read','path':'~^cam1_'}]},
]}


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


def describe(p,path,src='127.0.0.2'):
    with socket.create_connection(('127.0.0.1',p),timeout=3,source_address=(src,0)) as s:
        s.sendall(f'DESCRIBE rtsp://127.0.0.1:{p}/{path} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n'.encode())
        return int(s.makefile('rb').readline().split()[1])


def eventually(predicate,seconds=12):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if predicate():
                return
        except (OSError,ValueError,IndexError):
            pass
        time.sleep(.12)
    raise AssertionError('Synthetic MediaMTX state did not converge')


class Unified(unittest.TestCase):
    def test_config_separates_ingest_and_legacy_public_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp)
            (d/'mediamtx.yml').write_text(yaml.safe_dump(ORIGINAL))
            with patch.object(media.db,'ROOT',d):
                cfg,published,err=media.unified_config(
                    ['cam1','cam2'],{**state.DEFAULT,'record':['cam1']},'test',{'cam1':'/synthetic'})
                self.assertEqual(err,'')
                self.assertEqual(published,{'cam1_main','cam1_sub'})
                self.assertEqual(set(cfg['paths']),{'ingest/cam1_main','ingest/cam1_sub','ingest/cam2_main','ingest/cam2_sub','cam1_main','cam1_sub'})
                self.assertIn('/%path/',cfg['paths']['ingest/cam1_main']['recordPath'])
                self.assertEqual(cfg['authInternalUsers'][-1]['permissions'],[
                    {'action':'read','path':'cam1_main'},{'action':'read','path':'cam1_sub'}])
                (d/'panel-settings.json').write_text('{"interfaces":{"output":"test"}}')
                denied=media.unified_config(['cam1'],state.DEFAULT,'test')
                self.assertEqual(denied[1],set())
                self.assertIn('interface-bound',denied[2])
                self.assertEqual(set(denied[0]['paths']),{'ingest/cam1_main','ingest/cam1_sub'})

    @unittest.skipUnless(shutil.which('ffmpeg') and (ROOT/'bin/mediamtx').is_file(),'FFmpeg/MediaMTX required')
    def test_export_removal_preserves_live_internal_publisher(self):
        p,a=port(),port()
        while a==p:a=port()
        with tempfile.TemporaryDirectory() as tmp:
            d=pathlib.Path(tmp)
            (d/'mediamtx.yml').write_text(yaml.safe_dump(ORIGINAL))
            cfg_path=d/'test.yml'
            with patch.object(media.db,'ROOT',d), patch.object(media,'webrtc_enabled',return_value=False), contextlib.ExitStack() as stack:
                def config(enabled):
                    cfg,_,_=media.unified_config(['cam1'],{**state.DEFAULT,'rtsp':enabled},'synthetic-token',
                                                 bridge=False,address=f'127.0.0.1:{p}',api_port=a)
                    media.state.atomic(cfg_path,yaml.safe_dump(cfg).encode())
                config(True)
                m=subprocess.Popen([ROOT/'bin/mediamtx',cfg_path],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                stack.callback(media.stop,m)
                eventually(lambda: 'cam1_main' in media.observed('synthetic-token',a))
                f=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-re','-f','lavfi','-i','color=c=red:s=160x90:r=10',
                                    '-c:v','libx264','-threads','1','-tune','zerolatency','-f','rtsp','-rtsp_transport','tcp',
                                    f'rtsp://127.0.0.1:{p}/ingest/cam1_main'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
                stack.callback(media.stop,f)
                eventually(lambda: describe(p,'ingest/cam1_main','127.0.0.1')==200)
                self.assertEqual(describe(p,'ingest/cam1_main'),401)
                self.assertEqual(describe(p,'cam1_main'),200)
                config(False)
                eventually(lambda: 'cam1_main' not in media.observed('synthetic-token',a))
                self.assertNotEqual(describe(p,'cam1_main'),200)
                self.assertEqual(describe(p,'ingest/cam1_main','127.0.0.1'),200)
                self.assertIsNone(m.poll())
                self.assertIsNone(f.poll())
