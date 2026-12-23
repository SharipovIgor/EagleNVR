import io,json,os,shutil,subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from eagle import range_export as cut,state

class RangeExport(unittest.TestCase):
    def test_plan_gap_and_keyframe_boundary(self):
        p=dict(first=0,last=5,keys=[0,1,2,3,4],fast=True,signature=('h264',640,360),origin=0)
        parts,summary=cut.plan_parts(100.2,109.5,[dict(at=100,probe=p),dict(at=106,probe=p)])
        self.assertEqual(summary['files'],2)
        self.assertAlmostEqual(summary['gapSeconds'],1)
        self.assertAlmostEqual(summary['fastLoss'],.8)
        self.assertTrue(summary['fastAvailable'])
        self.assertAlmostEqual(parts[0]['fast_start'],101)
        self.assertAlmostEqual(parts[-1]['end'],109.5)
        with self.assertRaises(state.Error):cut.plan_parts(200,210,[dict(at=100,probe=p)])
    def test_overlap_uses_next_source_boundary(self):
        p=dict(first=0,last=6,keys=[0,1,2,3,4,5],fast=True,signature=('h264',640,360),origin=0)
        parts,summary=cut.plan_parts(101,108,[dict(at=100,probe=p),dict(at=105,probe=p)])
        self.assertEqual(parts[0]['end'],105)
        self.assertEqual(parts[1]['start'],105)
        self.assertEqual(summary['gapSeconds'],0)
    def test_interval_rejects_oversize_or_invalid_camera(self):
        with patch.object(state,'cameras',return_value={'cam1':1}):
            self.assertEqual(cut.interval('cam1',100,110),(100,110))
            for args in [('cam2',100,110),('cam1',100,4000),('cam1',110,100),('cam1',float('nan'),110)]:
                with self.assertRaises(state.Error):cut.interval(*args)

    @unittest.skipUnless(all(shutil.which(x) for x in ('ffmpeg','ffprobe','prlimit')),'media tools unavailable')
    def test_real_multifile_export_and_owner_download(self):
        with tempfile.TemporaryDirectory(prefix='eagle-range-test-',dir='/dev/shm') as tmp:
            root=Path(tmp);rows=[]
            for i,color in enumerate(('red','blue')):
                p=root/f'{i}.mp4'
                subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',f'color={color}:s=160x90:r=10:d=3',
                                '-f','lavfi','-i','sine=frequency=440:sample_rate=8000:duration=3','-c:v','libx264','-threads:v','1','-g','10','-bf','0',
                                '-c:a','aac','-threads:a','1','-movflags','+frag_keyframe+empty_moov',str(p)],check=True,timeout=15)
                os.utime(p,(time.time()-20,time.time()-20))
                rows.append(dict(at=100+i*3,end=103+i*3,volume='test',file=p.name,size=p.stat().st_size))
            with patch.object(state,'cameras',return_value={'cam1':1}),patch.object(cut.playback_cache,'_available_memory',return_value=1024*1024*1024):
                with cut.selected('cam1',100.4,104.6,rows,lambda c:root/c['file']) as (parts,summary):
                    self.assertEqual(summary['files'],2)
                    self.assertAlmostEqual(summary['gapSeconds'],0,places=1)
                    for mode in ('exact','fast'):
                        folder=root/mode;folder.mkdir()
                        out=cut.render(parts,mode,folder,64*1024*1024)
                        info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_type,duration,nb_frames:format=duration','-of','json',str(out)],timeout=5))
                        duration=float(info['format']['duration'])
                        if mode=='exact':self.assertAlmostEqual(duration,4.2,delta=.2)
                        else:self.assertLess(duration,4.2)
                        self.assertTrue(any(s['codec_type']=='video' for s in info['streams']))
                result=cut.prepare('alice','cam1',100.4,104.6,'exact',rows,lambda c:root/c['file'])
                token=result['token']
                try:
                    class Handler:
                        def __init__(self,user):self.user=user;self.headers={};self.wfile=io.BytesIO()
                        def send_response(self,n):self.code=n
                        def send_header(self,k,v):self.headers[k]=v
                        def end_headers(self):pass
                    with self.assertRaises(state.Error):cut.download(Handler('bob'),token)
                    h=Handler('alice');cut.download(h,token)
                    self.assertEqual(h.code,200)
                    self.assertEqual(h.headers['Content-Type'],'video/mp4')
                    self.assertIn(b'ftyp',h.wfile.getvalue()[:24])
                    self.assertEqual(int(h.headers['Content-Length']),len(h.wfile.getvalue()))
                    with self.assertRaises(state.Error):cut.download(h,token)
                finally:cut.cleanup(token)

if __name__=='__main__':unittest.main()
