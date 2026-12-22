import ipaddress,urllib.parse,subprocess,json,os
from credentials import ROOT,read,save
from eagle.transport import local_url
from cryptography.fernet import Fernet
PRESETS={'samsung':('/profile2/media.smp','/profile3/media.smp'),'hikvision':('/Streaming/Channels/101','/Streaming/Channels/102'),'dahua':('/cam/realmonitor?channel=1&subtype=0','/cam/realmonitor?channel=1&subtype=1'),'axis':('/axis-media/media.amp','/axis-media/media.amp'),'reolink':('/h264Preview_01_main','/h264Preview_01_sub'),'xiongmai':('/user=admin&password=&channel=1&stream=0.sdp','/user=admin&password=&channel=1&stream=1.sdp')}
def cipher():
    path=ROOT/'stream-secret.key'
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
def store(name,streams):
    db=read('stream-sources.json',{});db[name]={k:cipher().encrypt(v.encode()).decode() for k,v in streams.items()};save('stream-sources.json',db)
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
