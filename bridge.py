#!/usr/bin/env python3
import os,sys,json,base64,urllib.request,subprocess,signal,fcntl,time,re,threading,http.client
from contextlib import contextmanager
from pathlib import Path
from rtp_publish import Publisher
from credentials import camera_auth,read
from stream_metrics import StreamMeter
from eagle.stream_recovery import connection_timeout,retry_seconds
ROOT=Path(__file__).resolve().parent
CAM=json.loads((ROOT/'cameras.json').read_text())['cameras']
def request(ip,path,method='GET',data=None,timeout=25):
    token=base64.b64encode(camera_auth(ip).encode()).decode()
    headers={'Authorization':'Basic '+token}
    if data is not None: headers['Content-Type']='application/json'
    return urllib.request.urlopen(urllib.request.Request('http://'+ip+path,data=data,headers=headers,method=method),timeout=timeout)
@contextmanager
def stream_request(ip,path,timeout=25):
    token=base64.b64encode(camera_auth(ip).encode()).decode()
    conn=http.client.HTTPConnection(ip,80,timeout=timeout)
    headers={'Authorization':'Basic '+token,'User-Agent':'HiIpcam/V100R003 VodClient/1.0.0','Connection':'Keep-Alive','Cache-Control':'no-cache','Content-Length':'0'}
    try:
        conn.request('GET','http://'+ip+':80'+path,headers=headers)
        r=conn.getresponse()
        if r.status!=200:raise RuntimeError('stream HTTP '+str(r.status))
        yield r
    finally:conn.close()

def readexact(r,n):
    b=r.read(n)
    if len(b)!=n: raise EOFError('camera disconnected')
    return b
def recovery_delay(path):
    if not path.endswith('_sub'):return 10
    try:metrics=read(path+'.metrics.json',{})
    except (OSError,ValueError,TypeError):metrics={}
    return retry_seconds(path,metrics,time.time())

def main():
    path=os.environ.get('MTX_PATH') or sys.argv[1]
    path=path.removeprefix('ingest/')
    cam,stream=path.split('_')
    from universal import run
    run(cam,stream,path)
    ip=CAM[cam]; main=stream=='main'; num=11 if main else 12; pt=97 if main else 96
    codec='hevc' if main else 'h264'
    stopped=threading.Event()
    revision=ROOT/(cam+'.revision')
    initial_revision=revision.read_text() if revision.exists() else ''
    requested=threading.Event()
    started_event=threading.Event()
    def keyframes():
        endpoint='/NetSDK/Video/encode/channel/'+('1' if main else '2')+'/requestKeyFrame'
        if main:
            # Preserve recording stream behavior during this Sub-only trial.
            while not stopped.wait(2.5):
                try:
                    with request(ip,endpoint,'PUT',b'') as resp:resp.read(1024)
                except Exception as e:print(path,'keyframe request:',e,file=sys.stderr,flush=True)
            return
        last=0
        while not stopped.is_set():
            request_now=requested.wait(2.5)
            if stopped.is_set():break
            now=time.monotonic()
            if (request_now or not started_event.is_set()) and now-last>=2.5:
                requested.clear();last=now
                try:
                    with request(ip,endpoint,'PUT',b'',timeout=5) as resp:resp.read(1024)
                except Exception as e:print(path,'keyframe request:',type(e).__name__,file=sys.stderr,flush=True)
            elif request_now:
                if stopped.wait(max(.05,2.5-(now-last))):break
    with request(ip,'/NetSDK/Video/encode/channel/'+('101' if main else '102'),timeout=connection_timeout(path)) as r:
        fps=int(json.load(r)['frameRate'])
    meter=StreamMeter(path,fps)
    url=f'/livestream/{num}?action=play&enableSnapshot=true&media=video_audio_data'
    if main:time.sleep(5)
    lock=open(ROOT/(cam+'.lock'),'a')
    fcntl.flock(lock,fcntl.LOCK_EX)
    with open(ROOT/'connect.lock','a+') as gate:
        fcntl.flock(gate,fcntl.LOCK_EX)
        gate.seek(0)
        try:last=float(gate.read() or '0')
        except ValueError:last=0
        now=time.monotonic()
        if 0<=now-last<1.0:time.sleep(1.0-(now-last))
        gate.seek(0);gate.truncate();gate.write(str(time.monotonic()));gate.flush()
    with stream_request(ip,url,timeout=connection_timeout(path)) as r:
        hdr=b''
        while not hdr.endswith(b'\r\n\r\n'):
            hdr+=readexact(r,1)
            if len(hdr)>4096:raise ValueError('invalid stream header')
        fcntl.flock(lock,fcntl.LOCK_UN)
        lock.close()
        audio=re.search(rb"m=audio (0|8) G711/8000(?:/\d+)?",hdr,re.I)
        audio_pt=int(audio.group(1)) if audio else None
        publisher=None
        def stop(*_):
            raise SystemExit(0)
        signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
        if not main:requested.set()
        threading.Thread(target=keyframes,daemon=True).start()
        started=False
        params={}
        required={32,33,34} if main else {7,8}
        try:
            while True:
                if (revision.read_text() if revision.exists() else '') != initial_revision: return
                h=readexact(r,8)
                if h[0]!=36:raise ValueError('invalid frame magic')
                size=int.from_bytes(h[4:8],'big')
                if not 12<=size<=8*1024*1024:raise ValueError('invalid packet length')
                d=readexact(r,size)
                packet_pt=d[1]&127
                if packet_pt!=pt and packet_pt!=audio_pt:continue
                off=12+4*(d[0]&15)
                if d[0]&16:off+=4+4*int.from_bytes(d[off+2:off+4],'big')
                end=len(d)-(d[-1] if d[0]&32 else 0)
                frame=d[off:end]
                if packet_pt==audio_pt:
                    if publisher:publisher.send_audio(frame,int.from_bytes(d[4:8],"big"))
                    continue
                if not frame.startswith((b'\0\0\0\1',b'\0\0\1')):raise ValueError('non-Annex-B video')
                units=[u for u in re.split(rb'\x00\x00(?:\x00)?\x01',frame) if u]
                naltypes=[((u[0]>>1)&63) if main else (u[0]&31) for u in units]
                for typ,u in zip(naltypes,units):
                    if typ in required:params[typ]=u
                if not started:
                    key=any(16<=typ<=23 if main else typ==5 for typ in naltypes)
                    if not key or not required.issubset(params):continue
                    publisher=Publisher(path,main,fps,params,audio_pt,None if main else requested.set)
                    time.sleep(0.8)
                    started=True
                    started_event.set()
                    from eagle import diagnostics
                    diagnostics.log(path,'stream_connected')
                if units:
                    publisher.send(units,int.from_bytes(d[4:8],"big"))
                    meter.frame(len(frame))
        finally:
            stopped.set();requested.set()
            if publisher:publisher.close()
if __name__=='__main__':
    from eagle import diagnostics
    path=(os.environ.get('MTX_PATH') or (sys.argv[1] if len(sys.argv)>1 else 'unknown')).removeprefix('ingest/')
    diagnostics.log(path,'stream_connecting')
    try:
        main()
    except SystemExit as e:
        if e.code:
            delay=recovery_delay(path)
            diagnostics.log(path,'stream_disconnected',f'Publisher exited; retry in {delay} seconds','warning')
            time.sleep(delay)
        raise
    except Exception as exc:
        delay=recovery_delay(path)
        diagnostics.log(path,'stream_error',f'{type(exc).__name__}; retry in {delay} seconds','warning')
        print(path,'stream error:',type(exc).__name__,file=sys.stderr,flush=True)
        time.sleep(delay)
        raise SystemExit(1)
    finally:
        diagnostics.log(path,'stream_stopped')

