import ipaddress,urllib.parse,subprocess,json,os,hashlib,time
import credentials as credentials
from credentials import ROOT,read,save
from eagle.transport import local_url
from cryptography.fernet import Fernet
PRESETS={'samsung':('/profile2/media.smp','/profile3/media.smp'),'hikvision':('/Streaming/Channels/101','/Streaming/Channels/102'),'dahua':('/cam/realmonitor?channel=1&subtype=0','/cam/realmonitor?channel=1&subtype=1'),'axis':('/axis-media/media.amp','/axis-media/media.amp'),'reolink':('/h264Preview_01_main','/h264Preview_01_sub'),'xiongmai':('/user=admin&password=&channel=1&stream=0.sdp','/user=admin&password=&channel=1&stream=1.sdp')}
def cipher():
    path=credentials.ROOT/'stream-secret.key'
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f:f.write(Fernet.generate_key())
    except FileExistsError:pass
    return Fernet(path.read_bytes())
def urls(ip,data):
    preset=PRESETS.get(data.get('protocol'))
    result={}
    for i,mode in enumerate(('main','sub')):
        value=data.get(mode,'').strip() or ('rtsp://'+ip+preset[i] if preset else '')
        if not value and mode=='sub':continue
        u=urllib.parse.urlsplit(value)
        if u.scheme!='rtsp' or u.hostname!=ip or u.fragment:raise ValueError('RTSP URL must use selected camera IP')
        if u.username is not None:raise ValueError('Enter credentials in separate fields')
        user=data.get('username','');pw=data.get('password','')
        netloc=(urllib.parse.quote(user,safe='')+':'+urllib.parse.quote(pw,safe='')+'@' if user else '')+u.netloc
        result[mode]=urllib.parse.urlunsplit((u.scheme,netloc,u.path,u.query,''))
    return result
def probe(url):
    try:
        r=subprocess.run(['ffprobe','-v','error','-rtsp_transport','tcp','-show_entries','stream=codec_name,codec_type,width,height','-of','json',url],capture_output=True,timeout=12)
        streams=json.loads(r.stdout).get('streams',[])
        video=next(x for x in streams if x['codec_type']=='video')
        if r.returncode or not video.get('width') or not video.get('height'):raise ValueError()
        audio=next((x for x in streams if x.get('codec_type')=='audio'),{})
        return {**video,'audio_codec':audio.get('codec_name')}
    except Exception:raise ValueError('RTSP stream verification failed; check URL and credentials') from None
def verify_streams(streams):
    checked={url:probe(url) for url in set(streams.values())}
    return {mode:checked[url] for mode,url in streams.items()}

def _verified(name,encrypted,info):
    rows=read('stream-source-info.json',{})
    rows[name]={mode:{'digest':hashlib.sha256(value.encode()).hexdigest(),
                      'video':info[mode].get('codec_name'),'audio':info[mode].get('audio_codec'),'verified_at':time.time()}
                for mode,value in encrypted.items() if mode in info}
    save('stream-source-info.json',rows)

def store(name,streams,info=None):
    db=read('stream-sources.json',{})
    db[name]={k:cipher().encrypt(v.encode()).decode() for k,v in streams.items()}
    save('stream-sources.json',db)
    _verified(name,db[name],info or {})

def native_sources(cameras,with_revision=False):
    """Only use DIRECT paths with a codec probe bound to the actual encrypted source."""
    stored=read('stream-sources.json',{}); verified=read('stream-source-info.json',{})
    out={}
    if not isinstance(stored,dict) or not isinstance(verified,dict):return out
    for cam,ip in cameras.items():
        row=stored.get(cam,{})
        checks=verified.get(cam,{})
        if not isinstance(row,dict) or not isinstance(checks,dict):continue
        for mode,value in row.items():
            if mode not in ('main','sub') or not isinstance(value,str):continue
            meta=checks.get(mode,{})
            if not isinstance(meta,dict):continue
            if (meta.get('digest')!=hashlib.sha256(value.encode()).hexdigest()
                or meta.get('video') not in ('h264','hevc')
                or meta.get('audio') not in (None,'aac','pcm_alaw','pcm_mulaw')):continue
            try:
                url=cipher().decrypt(value.encode()).decode()
                u=urllib.parse.urlsplit(url)
                if u.scheme!='rtsp' or u.hostname!=ip or u.fragment or (u.port is not None and not 1<=u.port<=65535):continue
                out[cam+'_'+mode]=(url,meta.get('verified_at',0)) if with_revision else url
            except Exception:
                continue  # no secret or URL in logs; legacy bridge remains available
    return out

def verify_registered(name,cameras):
    if name not in cameras:raise ValueError('Unknown camera.')
    row=read('stream-sources.json',{}).get(name)
    if not row:raise ValueError('This camera uses NetSDK, not a native RTSP source.')
    decoded={mode:cipher().decrypt(value.encode()).decode() for mode,value in row.items() if mode in ('main','sub')}
    for url in decoded.values():
        if urllib.parse.urlsplit(url).hostname!=cameras[name]:raise ValueError('Verify registered camera address first.')
    info=verify_streams(decoded)
    # Reject stale measurements if the camera credentials or URLs changed concurrently.
    if read('stream-sources.json',{}).get(name)!=row:raise ValueError('Camera source changed. Retry verification.')
    _verified(name,row,info)
    return {'native':sorted(k for k in native_sources({name:cameras[name]}))}
def video_encoder(codec,mode):
    """Leave native H.264/HEVC untouched; cap quality-based VBR for legacy inputs."""
    if mode not in ('main','sub'):
        raise ValueError('Unknown stream profile')
    if codec in ('h264','hevc'):
        return ['-c:v','copy']
    cap,buffer=('2048k','4096k') if mode=='main' else ('256k','512k')
    return ['-c:v','libx264','-preset','veryfast','-crf','24','-maxrate',cap,'-bufsize',buffer,
            '-pix_fmt','yuv420p']

def audio_encoder(codec):
    # RTSP AAC is already supported by MediaMTX and browser MP4 playback.
    # Preserve other inputs' existing AAC-LC fallback for the archive.
    if codec=='aac':
        return ['-c:a','copy']
    return ['-c:a','aac','-profile:a','aac_low','-b:a','48k']


def stream_command(url,destination,info,mode):
    return ['ffmpeg','-nostdin','-loglevel','quiet','-rtsp_transport','tcp','-i',url,
            '-map','0:v:0',*video_encoder(info['codec_name'],mode),'-map','0:a:0?',
            *audio_encoder(info.get('audio_codec')),'-f','rtsp','-rtsp_transport','tcp',destination,
            # Same input, packet lengths only. No second network connection or decode.
            '-map','0:v:0','-c:v','copy','-flush_packets','1','-f','framecrc','pipe:1']


def run(name,mode,path):
    db=read('stream-sources.json',{}).get(name)
    if not db:return False
    url=cipher().decrypt(db.get(mode,db['main']).encode()).decode()
    # Remux compatible streams; transcode legacy video only.
    info=probe(url)
    # Publish real frame counters for the dashboard, including remuxed ONVIF streams.
    import signal,time
    cmd=stream_command(url,local_url(path),info,mode)
    from stream_metrics import StreamMeter
    meter=StreamMeter(path,None)
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True)
    from eagle import diagnostics
    connected=False
    def stop(*args):
        if proc.poll() is None:proc.terminate()
    signal.signal(signal.SIGTERM,stop)
    signal.signal(signal.SIGINT,stop)
    try:
        for line in proc.stdout:
            if line.startswith('0,'):
                meter.frame(int(line.split(',',5)[4]))
                if not connected:
                    diagnostics.log(path,'stream_connected');connected=True
    finally:
        stop()
        try:proc.wait(timeout=4)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
    raise SystemExit(proc.returncode)
