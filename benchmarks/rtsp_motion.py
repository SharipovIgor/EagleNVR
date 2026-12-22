"""Private, synthetic FFmpeg -> MediaMTX -> Eagle worker smoke test."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


def stop(p):
    if p.poll() is None:
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL)
            p.wait()


def main():
    port=free_port()
    with tempfile.TemporaryDirectory(prefix='eagle-motion-') as d, ExitStack() as stack:
        tmp=Path(d)
        def run(*args):
            logfile=stack.enter_context((tmp/(str(len(processes))+'.log')).open('w+'))
            p=subprocess.Popen(args,stdout=logfile,stderr=logfile,start_new_session=True)
            processes.append((p,logfile))
            stack.callback(stop,p)
            return p
        processes=[]
        conf=tmp/'mediamtx.yml'
        conf.write_text(f'''rtspAddress: 127.0.0.1:{port}
rtspTransports: [tcp]
rtmp: no
hls: no
webrtc: no
srt: no
moq: no
paths:
  all_others:
''')
        server=run(str(Path('bin/mediamtx').resolve()),str(conf))
        try:
            for _ in range(50):
                if server.poll() is not None:raise RuntimeError('MediaMTX exited')
                try:
                    with socket.create_connection(('127.0.0.1',port),.2):break
                except OSError:time.sleep(.1)
            else:raise RuntimeError('MediaMTX did not start')
            url=f'rtsp://127.0.0.1:{port}/ingest/cam1_sub'
            source="color=black:size=640x360:rate=15,drawbox=x=125:y=110:w=85:h=80:color=white:t=fill:enable='gte(t,9)*lt(t,17)*lt(mod(t,2),1)'"
            publisher=run('ffmpeg','-hide_banner','-loglevel','warning','-re','-f','lavfi','-i',source,
                          '-c:v','libx264','-threads','1','-preset','ultrafast','-tune','zerolatency',
                          '-g','15','-f','rtsp','-rtsp_transport','tcp',url)
            time.sleep(1)
            (tmp/'eagle.json').write_text(json.dumps(dict(detect=['cam1'],engine='cpu',
                                                        labels=['person','face','license_plate'],recognition_configured=True)))
            code=f'''from pathlib import Path
import credentials as db
from eagle import transport, ai
db.ROOT=Path({str(tmp)!r})
transport.UNIFIED_PORT={port}
ai.run()
'''
            worker=run(sys.executable,'-c',code)
            snapshots=[]
            for _ in range(22):
                time.sleep(1)
                if publisher.poll() is not None or worker.poll() is not None:raise RuntimeError('RTSP/AI process exited')
                status=tmp/'eagle-ai-status.json'
                if status.exists():
                    doc=json.loads(status.read_text())
                    if doc.get('active') and (not snapshots or doc['at']!=snapshots[-1]['at']):
                        snapshots.append(doc)
            assert len(snapshots)>=4, snapshots
            assert snapshots[0]['pipeline']['inferences_skipped']>0, snapshots[0]
            final=snapshots[-1]
            assert final['pipeline']['motion_frames']>=3, final
            assert final['pipeline']['inferences']>snapshots[0]['pipeline']['inferences'], final
            assert not (tmp/'recognition-index.sqlite3').exists(), final
            print(json.dumps(dict(snapshots=len(snapshots),start=snapshots[0]['pipeline'],end=final['pipeline'],
                                  enrichment_db_created=False), ensure_ascii=False))
        except BaseException:
            for _,f in processes:
                f.seek(0);print(f.read(),file=sys.stderr)
            raise


if __name__=='__main__':main()
