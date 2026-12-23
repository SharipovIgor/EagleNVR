"""Real, synthetic RTSP source -> direct MediaMTX ingest -> fMP4 recording."""
import contextlib,json,pathlib,shutil,socket,subprocess,tempfile,time,unittest
from unittest.mock import patch
import yaml
from eagle import media,state
from test_unified_media import port,eventually,describe
ROOT=pathlib.Path(__file__).resolve().parents[1]

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and (ROOT/'bin/mediamtx').exists(),'media tools required')
class NativeRecord(unittest.TestCase):
    def test_direct_h264_aac_recording_and_segment_notice(self):
        p,q,a=port(),port(),port()
        self.assertEqual(len({p,q,a}),3)
        with tempfile.TemporaryDirectory() as tmp,contextlib.ExitStack() as stack:
            d=pathlib.Path(tmp);service=d/'service';service.mkdir();(service/'eagle').mkdir()
            for filename in ('credentials.py','eagle/__init__.py','eagle/state.py','eagle/recording_schedule.py','eagle/regional.py','eagle/archive_notice.py'):
                shutil.copy2(ROOT/filename,service/filename)
            prefix=d/'archive';prefix.mkdir()
            original={'rtspAddress':':8554','authInternalUsers':[{'user':'any','ips':['127.0.0.1/32'],'permissions':[{'action':'read'}]}]}
            (service/'mediamtx.yml').write_text(yaml.safe_dump(original))
            upstream={'rtspAddress':f'127.0.0.1:{p}','rtspTransports':['tcp'],'rtmp':False,'hls':False,'webrtc':False,'srt':False,'moq':False,'paths':{'camera':{}}}
            ufile=d/'up.yml';ufile.write_text(yaml.safe_dump(upstream))
            proc=subprocess.Popen([ROOT/'bin/mediamtx',ufile],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,cwd=service);stack.callback(media.stop,proc)
            eventually(lambda:describe(p,'camera','127.0.0.1') in (200,404))
            feed=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-re','-f','lavfi','-i','testsrc2=s=160x90:r=10','-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-c:v','libx264','-threads','1','-g','10','-profile:v','baseline','-tune','zerolatency','-c:a','aac','-f','rtsp','-rtsp_transport','tcp',f'rtsp://127.0.0.1:{p}/camera'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            stack.callback(media.stop,feed);eventually(lambda:describe(p,'camera','127.0.0.1')==200)
            with patch.object(media.db,'ROOT',service),patch.object(media,'webrtc_enabled',return_value=False):
                cfg,_,_=media.unified_config(['cam1'],{**state.DEFAULT,'record':['cam1'],'rtsp':False},'test',{'cam1':str(prefix)},address=f'127.0.0.1:{q}',api_port=a,native={'cam1_main':f'rtsp://127.0.0.1:{p}/camera'})
            path=cfg['paths']['ingest/cam1_main'];self.assertNotIn('runOnInit',path);path['recordSegmentDuration']='2s'
            f=d/'down.yml';f.write_text(yaml.safe_dump(cfg))
            rec=subprocess.Popen([ROOT/'bin/mediamtx',f],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True,cwd=service);stack.callback(media.stop,rec)
            eventually(lambda:describe(q,'ingest/cam1_main','127.0.0.1')==200)
            r=subprocess.run(['ffmpeg','-nostdin','-v','error','-rtsp_transport','tcp','-i',f'rtsp://127.0.0.1:{q}/ingest/cam1_main','-map','0:v:0','-frames:v','10','-f','framemd5','-'],capture_output=True,text=True,timeout=15)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(sum(not l.startswith('#') for l in r.stdout.splitlines()),10)
            marker=service/'.eagle-archive-ready-cam1'
            eventually(lambda:marker.exists() and len(list(prefix.rglob('*.mp4')))>=2)
            closed=sorted(prefix.rglob('*.mp4'))[0]
            data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,codec_type','-of','json',str(closed)],timeout=6))
            self.assertEqual({s['codec_type']:s['codec_name'] for s in data['streams']},{'video':'h264','audio':'aac'})

if __name__=='__main__':unittest.main()
