"""Same-origin proxy for the LAN monitor. Signaling stays on loopback."""
import http.client
import re
import secrets
import ssl
import threading
import time
from urllib.parse import urlsplit

from .transport import WHEP_PORT, webrtc_enabled

START=re.compile(r'/api/whep/(cam[1-9][0-9]{0,5})/(main|sub)')
STOP=re.compile(r'/api/whep/stop/([A-Za-z0-9_-]{32})')
RESOURCE=re.compile(r'/ingest/(cam[1-9][0-9]{0,5})_(main|sub)/whep/[0-9a-fA-F-]{36}')
LOCK=threading.Lock()
OWNERS={}
INFLIGHT=0
MAX_SESSIONS=64
MAX_SDP=32768
STALE_SECONDS=7200


def upstream(method,path,body=None):
    conn=http.client.HTTPConnection('127.0.0.1',WHEP_PORT,timeout=9)
    try:
        headers={'Content-Type':'application/sdp'} if body is not None else {}
        conn.request(method,path,body=body,headers=headers)
        res=conn.getresponse()
        return res.status,res.headers,res.read(MAX_SDP+1)
    finally:
        conn.close()


def handle(h,cameras,validate_origin,origin_problem):
    global INFLIGHT
    err=lambda text,status:h.reply({'error':text},status)
    if not webrtc_enabled():return err('WebRTC preview disabled.',404)
    if not isinstance(h.connection,ssl.SSLSocket) or h.headers.get('X-Camera-Panel')!='1':
        return err('HTTPS panel session required.',403)
    try:validate_origin(h,required=True)
    except origin_problem:return err('Invalid origin.',403)
    stop=STOP.fullmatch(h.path)
    if stop:
        key=stop[1]
        with LOCK:
            item=OWNERS.get(key)
            if not item or item[0]!=h.user:
                return err('Preview session not found.',404)
            del OWNERS[key]
        try:upstream('DELETE',item[1])
        except (OSError,http.client.HTTPException):pass
        return h.send_data(204,b'')
    m=START.fullmatch(h.path)
    if not m or m[1] not in cameras:return err('Camera not found.',404)
    if h.headers.get('Content-Type')!='application/sdp' or h.headers.get('Transfer-Encoding'):
        return err('Expected application/sdp.',415)
    try:size=int(h.headers.get('Content-Length','0'))
    except ValueError:size=0
    if not 0<size<=MAX_SDP:return err('Invalid SDP size.',400)
    with LOCK:
        cutoff=time.monotonic()-STALE_SECONDS
        for key,item in list(OWNERS.items()):
            if item[2]<cutoff:del OWNERS[key]
        if len(OWNERS)+INFLIGHT>=MAX_SESSIONS:
            return err('WebRTC preview capacity reached.',503)
        INFLIGHT+=1
    try:
        offer=h.rfile.read(size)
        if len(offer)!=size:return err('Incomplete SDP.',400)
        path=f'/ingest/{m[1]}_{m[2]}/whep'
        status,headers,answer=upstream('POST',path,offer)
        location=urlsplit(headers.get('Location','')).path
        if status!=201 or len(answer)>MAX_SDP or not RESOURCE.fullmatch(location) or not location.startswith(path+'/'):
            return err('WebRTC stream unavailable.',502)
        key=secrets.token_urlsafe(24)
        with LOCK:
            OWNERS[key]=(h.user,location,time.monotonic())
        h.send_response(201)
        h.send_header('Location','/api/whep/stop/'+key)
        h.send_header('Content-Type','application/sdp')
        h.send_header('Cache-Control','no-store')
        h.send_header('Content-Length',str(len(answer)))
        h.end_headers()
        try:h.wfile.write(answer)
        except OSError:
            with LOCK:OWNERS.pop(key,None)
            try:upstream('DELETE',location)
            except (OSError,http.client.HTTPException):pass
    except (OSError,http.client.HTTPException,ValueError):
        return err('WebRTC stream unavailable.',502)
    finally:
        with LOCK:INFLIGHT-=1
