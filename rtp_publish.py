"""Minimal RTSP/TCP publisher for complete Annex-B H264/H265 access units."""
import socket,struct,secrets,threading,base64,time
from eagle.transport import local_port, local_url

def keyframe_feedback(data):
    # RTCP compound packets: accept only complete v2 PLI/FIR messages.
    p=0
    while p+4<=len(data):
        first,kind,words=struct.unpack_from('!BBH',data,p)
        size=(words+1)*4
        if first>>6!=2 or p+size>len(data):return False
        fmt=first&31
        if kind==206 and ((fmt==1 and size>=12) or (fmt==4 and size>=20)):return True
        p+=size
    return False

class Publisher:
    def __init__(self,path,hevc,fps,params,audio_pt=None,on_keyframe=None):
        self.url=local_url(path)
        self.on_keyframe=on_keyframe
        self.hevc=hevc;self.pt=97 if hevc else 96
        self.seq=secrets.randbelow(65536);self.timestamp=secrets.randbits(32);self.ssrc=secrets.randbits(32)
        self.audio_pt=audio_pt;self.audio_seq=secrets.randbelow(65536);self.audio_ts=secrets.randbits(32);self.audio_ssrc=secrets.randbits(32)
        self.video_base=self.timestamp;self.audio_base=self.audio_ts;self.source_clock=None;self.source_elapsed=0
        self.step=round(90000/fps);self.cseq=0;self.session=None;self.closed=False
        self.s=socket.create_connection(('127.0.0.1',local_port()),timeout=10)
        self.r=self.s.makefile('rb')
        b64=lambda x:base64.b64encode(x).decode()
        if hevc:
            fmt='sprop-vps='+b64(params[32])+';sprop-sps='+b64(params[33])+';sprop-pps='+b64(params[34])
            name='H265'
        else:
            sps=params[7]
            fmt='packetization-mode=1;profile-level-id='+sps[1:4].hex()+';sprop-parameter-sets='+b64(sps)+','+b64(params[8])
            name='H264'
        sdp=('v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=Camera\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\na=control:*\r\n'
             f'm=video 0 RTP/AVP {self.pt}\r\na=rtpmap:{self.pt} {name}/90000\r\na=fmtp:{self.pt} {fmt}\r\na=control:trackID=0\r\n').encode()
        if audio_pt in (0,8):
            codec='PCMA' if audio_pt==8 else 'PCMU'
            sdp+=f'm=audio 0 RTP/AVP {audio_pt}\r\na=rtpmap:{audio_pt} {codec}/8000/1\r\na=control:trackID=1\r\n'.encode()
        self.request('ANNOUNCE',self.url,{'Content-Type':'application/sdp'},sdp)
        h=self.request('SETUP',self.url+'/trackID=0',{'Transport':'RTP/AVP/TCP;unicast;interleaved=0-1;mode=record'})
        self.session=h['session'].split(';')[0]
        if audio_pt in (0,8):self.request('SETUP',self.url+'/trackID=1',{'Transport':'RTP/AVP/TCP;unicast;interleaved=2-3;mode=record'})
        self.request('RECORD',self.url,{'Range':'npt=0.000-'})
        self.s.settimeout(30)
        self.last_keepalive=time.monotonic()
        threading.Thread(target=self.drain,daemon=True).start()
    def message(self,method,url,headers=None,body=b''):
        self.cseq+=1
        h={'CSeq':str(self.cseq),'User-Agent':'camera-gateway'}
        if self.session:h['Session']=self.session
        h.update(headers or {})
        if body:h['Content-Length']=str(len(body))
        self.s.sendall((f'{method} {url} RTSP/1.0\r\n'+''.join(f'{k}: {v}\r\n' for k,v in h.items())+'\r\n').encode()+body)
    def request(self,method,url,headers=None,body=b''):
        self.message(method,url,headers,body)
        status=self.r.readline().decode().strip()
        h={}
        while True:
            line=self.r.readline()
            if not line or line==b'\r\n':break
            k,v=line.decode().split(':',1);h[k.lower()]=v.strip()
        if 'content-length' in h:self.r.read(int(h['content-length']))
        if not status.startswith('RTSP/1.0 200'):raise RuntimeError(method+' '+status)
        return h
    def drain(self):
        try:
            while not self.closed:
                b=self.r.read(1)
                if not b:break
                if b==b'$':
                    h=self.r.read(3)
                    if len(h)!=3:break
                    packet=self.r.read(int.from_bytes(h[1:3],'big'))
                    if h[0]==1 and self.on_keyframe and keyframe_feedback(packet):self.on_keyframe()
                else:
                    self.r.readline()
                    n=0
                    while True:
                        l=self.r.readline()
                        if not l or l==b'\r\n':break
                        if l.lower().startswith(b'content-length:'):n=int(l.split(b':')[1])
                    if n:self.r.read(n)
        except (OSError,ValueError):pass
    def packet(self,payload,mark=False):
        h=struct.pack('!BBHII',0x80,self.pt|(0x80 if mark else 0),self.seq,self.timestamp,self.ssrc)
        p=h+payload
        self.s.sendall(b'$\x00'+struct.pack('!H',len(p))+p)
        self.seq=(self.seq+1)&0xffff
    def source_time(self,source):
        if self.source_clock is None:self.source_clock=source
        delta=(source-self.source_clock+2**31)%2**32-2**31
        if delta>0:
            self.source_elapsed+=delta;self.source_clock=source
            delta=0
        return max(0,self.source_elapsed+delta)
    def send_audio(self,payload,source=None):
        if self.audio_pt not in (0,8):return
        if source is not None:self.audio_ts=(self.audio_base+round(self.source_time(source)*.008))&0xffffffff
        for i in range(0,len(payload),160):
            data=payload[i:i+160]
            p=struct.pack("!BBHII",0x80,self.audio_pt,self.audio_seq,self.audio_ts,self.audio_ssrc)+data
            self.s.sendall(b"$\x02"+struct.pack("!H",len(p))+p)
            self.audio_seq=(self.audio_seq+1)&65535;self.audio_ts=(self.audio_ts+len(data))&0xffffffff
    def send_nal(self,nal,last):
        lim=1200
        if len(nal)<=lim:
            self.packet(nal,last);return
        if self.hevc:
            typ=(nal[0]>>1)&63
            ind=bytes([(nal[0]&0x81)|(49<<1),nal[1]])
            data=nal[2:]; step=lim-3
            for i in range(0,len(data),step):
                end=i+step>=len(data)
                self.packet(ind+bytes([typ|(0x80 if i==0 else 0)|(0x40 if end else 0)])+data[i:i+step],last and end)
        else:
            typ=nal[0]&31;ind=(nal[0]&0xe0)|28
            data=nal[1:];step=lim-2
            for i in range(0,len(data),step):
                end=i+step>=len(data)
                self.packet(bytes([ind,typ|(0x80 if i==0 else 0)|(0x40 if end else 0)])+data[i:i+step],last and end)
    def send(self,units,source=None):
        if source is not None:self.timestamp=(self.video_base+round(self.source_time(source)*.09))&0xffffffff
        for i,nal in enumerate(units):
            if nal:self.send_nal(nal,i==len(units)-1)
        self.timestamp=(self.timestamp+self.step)&0xffffffff
        if time.monotonic()-self.last_keepalive>15:
            self.message('OPTIONS',self.url)
            self.last_keepalive=time.monotonic()
    def close(self):
        self.closed=True
        try:self.s.shutdown(socket.SHUT_RDWR)
        except OSError:pass
        self.s.close()

