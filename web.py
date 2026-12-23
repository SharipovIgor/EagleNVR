#!/usr/bin/env python3
import base64,datetime,hmac,hashlib,ipaddress,json,os,re,secrets,threading,urllib.parse,urllib.request,urllib.error,subprocess,signal,time,socket,struct
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
from credentials import ROOT,read,save,camera_auth
import ssl
from html import escape
import webssh
from updates import releases as eagle_releases
import updates
import sys
from eagle import api as eagle, state as eagle_state
from eagle.transport import local_url,webrtc_enabled
from eagle import whep, ntp as recorder_ntp
eagle_state.load_env()

def request(*args, **kwargs):
    # The bridge reads cameras.json on import. Keep account and SSH management
    # available independently of camera provisioning.
    from bridge import request as send
    return send(*args, **kwargs)
from stream_metrics import stream_status
from eagle import commission,link,onvif,linux_auth,session
from system_network import system_network,helper as system_helper
LOCK=threading.RLock()
# Bound the total number of concurrent decoders. The monitor has 64 cells.
PREVIEW_LIMIT=64
PREVIEW_LOCK=threading.Lock()
PREVIEW_COUNT=0
def reserve_previews(n):
    global PREVIEW_COUNT
    with PREVIEW_LOCK:
        if not 1<=n<=PREVIEW_LIMIT or PREVIEW_COUNT+n>PREVIEW_LIMIT:return False
        PREVIEW_COUNT+=n;return True
def release_previews(n):
    global PREVIEW_COUNT
    with PREVIEW_LOCK:PREVIEW_COUNT-=n
LAN=ipaddress.ip_network(os.getenv('WEB_ALLOWED_NET','192.168.0.0/20'))
from system_network import camera_net,set_roles
CAMNET=camera_net()
KEYS={'frameRate','constantBitRate','keyFrameInterval','bitRateControlType','resolution'}
def cams():return read('cameras.json',{'cameras':{}})['cameras']
def digest(password,salt):return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def set_panel(user,password):
    salt=secrets.token_hex(16);save('panel-auth.json',{'username':user,'salt':salt,'hash':digest(password,salt)})
def init_panel():
    if not (ROOT/'panel-auth.json').exists():
        legacy=ROOT/'.web-password'
        if legacy.exists():
            set_panel('admin',legacy.read_text().strip())
        else:
            # No usable account until setup completes. Only the setup route accepts admin / blank.
            if not (ROOT/'.setup-code').exists():
                fd=os.open(ROOT/'.setup-code',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'w') as f:f.write(secrets.token_urlsafe(18))
            set_panel('admin',secrets.token_urlsafe(40))

def setup_pending():
    return (ROOT/'.setup-code').is_file() and not (ROOT/'users.json').exists()

def setup_page(handler):
    local=ipaddress.ip_address(handler.client_address[0]).is_loopback
    if not isinstance(handler.connection,ssl.SSLSocket):
        return handler.reply({'error':'Use HTTPS for setup.'},403)
    if handler.command=='GET' and handler.path=='/':
        code='' if local else '<label>One-time code from .setup-code<input name="code" required></label>'
        page="""<!DOCTYPE html><meta name="viewport" content="width=device-width, initial-scale=1"><title>Eagle · Setup</title>
<style>body{background:#0d2238;color:#19344c;font:16px system-ui}form{background:white;max-width:360px;margin:8vh auto;padding:32px;border-radius:16px}input,button{display:block;box-sizing:border-box;width:100%;padding:12px;margin:7px 0 15px}button{background:#1567b6;color:white;border:0;border-radius:6px}p{padding:12px;background:#fff1ca}</style>
<form method="post" action="/setup"><h2>Eagle AI NVR</h2><p>Set a new administrator password before continuing.</p>
<label>Username<input name="user" value="admin" readonly></label>
<label>Current password · leave blank<input type="password" name="current" autocomplete="current-password"></label>"""+code+"""
<label>New password<input type="password" name="password" required autocomplete="new-password"></label>
<label>Repeat password<input type="password" name="repeat" required autocomplete="new-password"></label><button>Activate administrator</button></form>"""
        return handler.send_data(200,page.encode(),'text/html; charset=utf-8')
    if handler.command=='POST' and handler.path=='/setup':
        try:
            webssh.origin(handler,required=True)
            n=int(handler.headers['Content-Length'])
            if not 0<n<=16384:raise ValueError()
            form=urllib.parse.parse_qs(handler.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=6)
            pwd=form['password'][0]
            validate_credentials('admin',pwd,True)
            if form['user']!=['admin'] or form['current']!=[''] or form['repeat']!=[pwd]:raise ValueError()
            with LOCK:
                if not setup_pending():raise ValueError()
                code=ROOT/'.setup-code'
                if not local and not hmac.compare_digest(code.read_text().strip(),form['code'][0]):raise ValueError()
                set_panel('admin',pwd)
                code.unlink()
            handler.send_response(303);handler.send_header('Location','/');handler.end_headers();return
        except (KeyError,TypeError,ValueError,OSError,webssh.Problem):pass
    return handler.reply({'error':'Complete initial setup. Check the code and matching passwords.'},403)

def local_users():
    legacy=read('panel-auth.json',{})
    return read('users.json',{legacy['username']:{'salt':legacy['salt'],'hash':legacy['hash'],'role':'admin','enabled':True}})
def users():
    db=local_users()
    for name,row in linux_auth.records().items():
        db.setdefault(name,dict(row,linux=True))
    return db
def valid_user(user,password):
    if not isinstance(password,str):return False
    if user not in local_users():return linux_auth.verify(user,password)
    d=users().get(user)
    return bool(d and d['enabled'] and hmac.compare_digest(digest(password,d['salt']),d['hash']))
def public_users():
    return [{'username':u,'role':d['role'],'enabled':d['enabled'],'linux':bool(d.get('linux')),'managed':bool(d.get('managed'))} for u,d in users().items()]
def update_user(actor,data):
    db=local_users();u=data.get('username','');action=data.get('action')
    if u in linux_auth.roles() or u=='root':raise ValueError('Manage this account on Linux.')
    old = db.get(u)
    if action=='delete':
        if u==actor:raise ValueError('Cannot delete current account')
        if u not in db:raise ValueError('Unknown user')
        del db[u]
    elif action=='save':
        role=data.get('role');pw=data.get('password','')
        if role not in ('admin','operator','viewer'):raise ValueError('Unsupported role')
        if not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}',u):raise ValueError('Invalid username')
        if u==actor and (role!='admin' or not data.get('enabled')):raise ValueError('Cannot disable or demote current administrator')
        d=dict(db.get(u,{}))
        if pw and old:
            current=data.get('current')
            if not isinstance(current,str) or not hmac.compare_digest(digest(current,old['salt']),old['hash']):
                raise ValueError('Enter the current password of the account being edited.')
            if current==pw:raise ValueError('Choose a different password.')
        if pw or not d:
            validate_credentials(u,pw,True);salt=secrets.token_hex(16);d.update(salt=salt,hash=digest(pw,salt))
        d.update(role=role,enabled=bool(data.get('enabled')));db[u]=d
    else:raise ValueError('Invalid action')
    if not any(d['enabled'] and d['role']=='admin' for d in [*db.values(),*linux_auth.records().values()]):raise ValueError('At least one enabled administrator required')
    if u in db and (not db[u]['enabled'] or db[u]['role']!='admin' or (data.get('password') and actor!=u)):
        db[u].pop('webssh_key',None)
    save('users.json',db)
    if old != db.get(u):webssh.invalidate(u);session.revoke_user(u)
    return public_users()
def get(ip,path):
    with request(ip,path) as r:return json.load(r)
def put(ip,path,data):
    with request(ip,path,'PUT',json.dumps(data).encode()) as r:r.read(4096)
def bump(name): (ROOT/(name+'.revision')).write_text(secrets.token_hex(12))
def validate_credentials(user,password,panel=False):
    if not isinstance(user,str) or not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}',user):raise ValueError('Invalid username')
    if not isinstance(password,str) or (not panel and len(password)>128):raise ValueError('Invalid camera password')
    if panel and (not password.strip() or len(password.encode())>4096):raise ValueError('Choose a non-blank password within the login request size limit.')
def check_camera(ip,user,password):
    h={'Authorization':'Basic '+base64.b64encode((user+':'+password).encode()).decode()}
    for ch in ('101','102'):
        with urllib.request.urlopen(urllib.request.Request('http://'+ip+'/NetSDK/Video/encode/channel/'+ch,headers=h),timeout=12) as r:
            if 'frameRate' not in json.load(r):raise ValueError('Invalid camera response')
def save_camera_auth(ip,user,password):
    db=read('camera-auth.json',{});db[ip]=__import__('credentials').seal(user,password);save('camera-auth.json',db)
def endpoint(stream):return '/NetSDK/Video/encode/channel/'+('101' if stream=='main' else '102')
def protocol(name):
    kind=read('cameras.json',{}).get('identities',{}).get(name,{}).get('protocol')
    return kind or ('rtsp' if name in read('stream-sources.json',{}) else 'netsdk')

def sdk_only(name):
    if protocol(name)!='netsdk':raise ValueError('This control requires NetSDK. Use Encoding for ONVIF video settings.')

def registered_onvif(name,ip,credentials=None):
    from universal import cipher
    ident=read('cameras.json',{})['identities'][name]
    dev,src=link.interface(CAMNET)
    conn=link.Connection(dev,src,ip,ident['mac'])
    ep=ident.get('endpoint')
    if not ep:
        urls=commission.ws_discover(src,2.5).get(ip,{}).get('xaddrs',[])
        if not urls:raise ValueError('ONVIF service did not answer discovery. Retry.')
        ep=onvif.endpoint(urls[0],ip)
    src_url=urllib.parse.urlsplit(cipher().decrypt(read('stream-sources.json',{})[name]['main'].encode()).decode())
    if src_url.hostname!=ip or not conn.mac:raise ValueError('Check registered ONVIF identity.')
    auth=tuple(urllib.parse.unquote(v or '') for v in (src_url.username,src_url.password))
    cam=onvif.Camera(conn,ep,credentials or auth)
    if ident.get('serial') and cam.info()['serial']!=ident['serial']:raise ValueError('ONVIF serial mismatch.')
    return cam

# Only verified ONVIF PTZ-capable profiles receive movement. Reuse a
# short-lived client to avoid rediscovering capabilities for each held arrow.
PTZ_CLIENTS={}
PTZ_LOCKS={}
PTZ_TIMERS={}
PTZ_STATE_LOCK=threading.RLock()

def camera_ptz_lock(name):
    with PTZ_STATE_LOCK:return PTZ_LOCKS.setdefault(name,threading.RLock())

def ptz_client(name,ip):
    stamps=[]
    for item in ('cameras.json','stream-sources.json','camera-auth.json'):
        try:stamps.append((ROOT/item).stat().st_mtime_ns)
        except OSError:stamps.append(0)
    key=(ip,tuple(stamps));now=time.monotonic()
    with PTZ_STATE_LOCK:
        cached=PTZ_CLIENTS.get(name)
        if cached and cached[0]==key and cached[1]>now:return cached[2]
    client=registered_onvif(name,ip)
    with PTZ_STATE_LOCK:
        if len(PTZ_CLIENTS)>=64 and name not in PTZ_CLIENTS:PTZ_CLIENTS.pop(next(iter(PTZ_CLIENTS)))
        PTZ_CLIENTS[name]=(key,now+45,client)
    return client

def ptz_cancel_timer(name):
    with PTZ_STATE_LOCK:
        entry=PTZ_TIMERS.pop(name,None)
        if entry:entry[1].cancel()

def ptz_watchdog(name,client):
    # Independent Stop after a short movement lease. Even when a web browser
    # drops its connection, the camera's own ONVIF timeout + this stop bound motion.
    ptz_cancel_timer(name);token=object()
    def halt():
        with camera_ptz_lock(name):
            with PTZ_STATE_LOCK:
                current=PTZ_TIMERS.get(name)
                if not current or current[0] is not token:return
                PTZ_TIMERS.pop(name,None)
            try:client.ptz({'action':'stop'})
            except Exception as e:print('PTZ watchdog stop:',name,type(e).__name__,flush=True)
    timer=threading.Timer(2.2,halt);timer.daemon=True
    with PTZ_STATE_LOCK:PTZ_TIMERS[name]=(token,timer)
    timer.start()

def camera_ptz(name,ip,changes=None):
    if changes is not None and (not isinstance(changes,dict) or type(changes.get('action')) is not str):
        raise ValueError('Invalid PTZ command.')
    paused=name in eagle_state.policy().get('paused',[])
    if paused and not (changes and changes['action']=='stop'):
        if changes is not None:raise ValueError('Camera is disabled.')
        return {'supported':False,'reason':'Camera disabled.'}
    if protocol(name)!='onvif':
        if changes is not None:raise ValueError('No verified PTZ capability for this camera protocol.')
        return {'supported':False,'reason':'No compatible ONVIF PTZ capability.'}
    with camera_ptz_lock(name):
        client=ptz_client(name,ip)
        if changes is None:return client.ptz()
        action=changes['action']
        # Watchdog is armed only for valid bounded-movement calls. The ONVIF
        # adapter rejects unsupported axes and malformed numerical input.
        if action=='move':
            try:result=client.ptz(changes)
            except Exception:raise
            if result.get('ok'):ptz_watchdog(name,client)
            return result
        result=client.ptz(changes)
        if action=='stop' and result.get('ok'):ptz_cancel_timer(name)
        return result

def native_camera_osd(name,ip,changes=None):
    if protocol(name)=='onvif':
        out=registered_onvif(name,ip).osd(changes);out['name_writable']=bool(out.get('capabilities',{}).get('name'));return out
    if protocol(name)!='netsdk':
        return {'supported':False,'reason':'Native OSD support depends on camera protocol and firmware.'}
    sdk_only(name);ep=endpoint('main')
    cfg=get(ip,ep)
    if not isinstance(cfg.get('channelNameOverlay'),dict) or not isinstance(cfg.get('datetimeOverlay'),dict):
        return {'supported':False,'reason':'This camera does not expose native OSD controls.'}
    props=get(ip,ep+'/properties')
    writable=props.get('channelNameProperty',{}).get('mode')=='rw'
    if changes is not None:
        if not isinstance(changes,dict) or not set(changes)<= {'name','show_name','show_time'} or not changes:raise ValueError('Invalid native OSD settings.')
        for key in ('show_name','show_time'):
            if key in changes and type(changes[key]) is not bool:raise ValueError('Invalid native OSD toggle.')
        if 'name' in changes and (not writable or not isinstance(changes['name'],str) or not 1<=len(changes['name'].encode())<=48 or any(ord(x)<32 or ord(x)==127 for x in changes['name'])):
            raise ValueError('Use a supported camera title (1–48 UTF-8 bytes).')
        before=cfg
        changed=False
        # The encoder parent owns the name; use the device's existing full-config
        # write pattern only when the title actually changed. Keep every other key.
        if 'name' in changes and changes['name']!=cfg.get('channelName'):
            put(ip,ep,{**cfg,'channelName':changes['name']});changed=True
        for key,field in (('show_name','channelNameOverlay'),('show_time','datetimeOverlay')):
            if key not in changes:continue
            current=get(ip,ep+'/'+field)
            if not isinstance(current,dict) or type(current.get('enabled')) is not bool:raise ValueError('Camera did not expose a writable overlay.')
            if current['enabled']!=changes[key]:
                put(ip,ep+'/'+field,{**current,'enabled':changes[key]});changed=True
                if get(ip,ep+'/'+field).get('enabled') is not changes[key]:raise ValueError('Camera did not confirm its overlay change.')
        cfg=get(ip,ep) if changed else cfg
        if any(cfg.get(k)!=before.get(k) for k in KEYS):raise ValueError('Camera changed unrelated encoding settings; inspect camera configuration.')
        if ('name' in changes and cfg.get('channelName')!=changes['name'] or
            'show_name' in changes and cfg['channelNameOverlay'].get('enabled') is not changes['show_name'] or
            'show_time' in changes and cfg['datetimeOverlay'].get('enabled') is not changes['show_time']):
            raise ValueError('Camera did not confirm native OSD settings.')
    return {'supported':True,'name':cfg.get('channelName',''),'name_writable':writable,'show_name':bool(cfg['channelNameOverlay'].get('enabled')),'show_time':bool(cfg['datetimeOverlay'].get('enabled')),'date_format':cfg['datetimeOverlay'].get('dateFormat',''),'time_format':cfg['datetimeOverlay'].get('timeFormat'),'stream_note':'Main stream OSD. This NetSDK firmware does not expose independent Sub Stream OSD controls.'}

def apply_video(name,ip,stream,data):
    if protocol(name)=='onvif':return registered_onvif(name,ip).video(stream,data)
    sdk_only(name)
    if not data or not set(data)<=KEYS:raise ValueError('Invalid settings')
    ep=endpoint(stream);cfg=get(ip,ep);props=get(ip,ep+'/properties')
    for k,v in data.items():
        p=props.get(k+'Property',{})
        if p.get('mode')!='rw':raise ValueError(k+' is read-only')
        if 'opt' in p and v not in p['opt']:raise ValueError(k+' unsupported')
        if 'min' in p and (type(v)!=int or not p['min']<=v<=p['max']):raise ValueError(k+' outside supported range')
        cfg[k]=v
    put(ip,ep,cfg);out=get(ip,ep);bump(name)
    if any(out.get(k)!=v for k,v in data.items()):raise ValueError('Camera did not confirm all changes')
    return 'Verified'
IMAGE_FIELDS={
    'brightnessLevel':('/NetSDK/Video/input/channel/1','Brightness'),
    'contrastLevel':('/NetSDK/Video/input/channel/1','Contrast'),
    'saturationLevel':('/NetSDK/Video/input/channel/1','Saturation'),
    'sharpnessLevel':('/NetSDK/Video/input/channel/1','Sharpness'),
    'hueLevel':('/NetSDK/Video/input/channel/1','Hue'),
    'powerLineFrequencyMode':('/NetSDK/Video/input/channel/1','Anti-flicker frequency (Hz)'),
    'flipEnabled':('/NetSDK/Video/input/channel/1','Flip'),
    'mirrorEnabled':('/NetSDK/Video/input/channel/1','Mirror'),
    'irCutFilter.irCutMode':('/NetSDK/Image','Day / night mode'),
    'irCutFilter.irCutControlMode':('/NetSDK/Image','IR-cut control'),
    'sceneMode':('/NetSDK/Image','Scene mode'),
    'exposureMode':('/NetSDK/Image','Exposure'),
    'awbMode':('/NetSDK/Image','White balance'),
    'lowlightMode':('/NetSDK/Image','Low light mode'),
    'BLcompensationMode':('/NetSDK/Image','Backlight compensation'),
    'imageStyle':('/NetSDK/Image','Image style'),
    'WDR.WDRStrength':('/NetSDK/Image','WDR strength'),
    'denoise3d.denoise3dStrength':('/NetSDK/Image','3D noise reduction'),
    'manualSharpness.sharpnessLevel':('/NetSDK/Image','Manual sharpening'),
}
def image_value(cfg,key):
    for part in key.split('.'):cfg=cfg[part]
    return cfg
def image_prop(props,key):
    parts=key.split('.')
    for part in parts[:-1]:props=props.get(part,{})
    return props.get(parts[-1]+'Property',{})
def image_data(ip):
    groups={};result=[]
    for key,(ep,label) in IMAGE_FIELDS.items():
        if ep not in groups:
            try:groups[ep]=(get(ip,ep),get(ip,ep+'/properties'))
            except Exception:groups[ep]=({}, {})
        cfg,props=groups[ep];p=image_prop(props,key)
        if p.get('mode')!='rw':continue
        try:v=image_value(cfg,key)
        except (KeyError,TypeError):continue
        result.append({'key':key,'label':label,'value':v,'property':p,'group':'Basic' if ep.endswith('/1') else 'Advanced'})
    if not result:raise ValueError('Image settings unavailable')
    return result
def apply_image(ip,data):
    if not isinstance(data,dict) or not data or not set(data)<=set(IMAGE_FIELDS):raise ValueError('Invalid image settings')
    groups={};updates={}
    for key,v in data.items():
        ep,_=IMAGE_FIELDS[key]
        if ep not in groups:groups[ep]=(get(ip,ep),get(ip,ep+'/properties'))
        cfg,props=groups[ep];p=image_prop(props,key)
        if p.get('mode')!='rw':raise ValueError(key+' is not writable')
        if p.get('type')=='boolean' and type(v)!=bool:raise ValueError(key+' requires boolean')
        if p.get('type')=='integer' and type(v)!=int:raise ValueError(key+' requires integer')
        if 'opt' in p and v not in p['opt']:raise ValueError(key+' unsupported')
        if 'min' in p and (type(v)!=int or not p['min']<=v<=p['max']):raise ValueError(key+' outside supported range')
        parts=key.split('.');out=updates.setdefault(ep,{})
        if len(parts)==1:out[key]=v
        else:
            out.setdefault(parts[0],dict(cfg[parts[0]]))[parts[1]]=v
    for ep,update in updates.items():
        put(ip,ep,update);actual=get(ip,ep)
        if any(image_value(actual,k)!=v for k,v in data.items() if IMAGE_FIELDS[k][0]==ep):raise ValueError('Camera did not confirm all image changes')
    return 'Verified'
def device_info(ip):
    d=get(ip,'/NetSDK/System/deviceInfo')
    return {k:d.get(k) for k in ('deviceName','model','firmwareVersion','hardwareVersion') if d.get(k) is not None}
NETWORK_EP='/NetSDK/Network/interface/4/lan'
DEVICE_EP='/NetSDK/System/deviceInfo'
NETWORK_KEYS=('addressingType','dhcp','staticIP','staticNetmask','staticGateway')
def onvif_network(name,action,data):
    import universal
    doc=read('cameras.json',{})
    old=doc['cameras'][name]
    identity=doc['identities'][name]
    mac=identity['mac']
    pending=read('network-pending.json',{})
    dev,src=link.interface(CAMNET)
    if action=='network':
        if name in pending:raise ValueError('Verify the pending address first.')
        if data.get('mode')!='static':raise ValueError('ONVIF supports static address changes here.')
        target,mask,gw=commission.target(data,CAMNET,dev,old)
        camera=registered_onvif(name,old)
        before=camera.network()
        link.verify(dev,old,mac)
        pending[name]=dict(target=target,old=old,gw=gw,device=camera.device)
        save('network-pending.json',pending)
        try:
            if camera.set_address(before['token'],target,CAMNET.prefixlen):
                return dict(message='Restart the camera, then verify the new address.',reachable=False)
        except (OSError,ValueError):pass
    entry=pending.get(name)
    if not entry:raise ValueError('No pending ONVIF change.')
    target=camera_address(data['ip'])
    if target not in (entry['target'],old) or any(v==target for k,v in cams().items() if k!=name):
        raise ValueError('Choose the pending address or original camera address.')
    if action=='network':time.sleep(2)
    try:
        link.verify(dev,target,mac)
        url=urllib.parse.urlsplit(universal.cipher().decrypt(read('stream-sources.json',{})[name]['main'].encode()).decode())
        auth=tuple(urllib.parse.unquote(v or '') for v in (url.username,url.password))
        client=onvif.Camera(link.Connection(dev,src,target,mac),entry['device'],auth)
        actual=client.network()
        if identity.get('serial') and actual['serial']!=identity['serial']:raise ValueError('Wrong camera.')
        if target!=old:
            if actual['gateway']!=entry['gw']:client.gateway(entry['gw'])
            if client.network()['gateway']!=entry['gw']:raise ValueError('Gateway not confirmed.')
            streams=universal.urls(target,dict(username=auth[0],password=auth[1],**client.streams()))
            info=universal.verify_streams(streams)
            universal.store(name,streams,info)
            doc['cameras'][name]=target
            identity['endpoint']=entry['device']
            save('cameras.json',doc)
            bump(name)
    except (ValueError,OSError):
        return dict(message='Address pending. Verify the camera after it restarts.',reachable=False)
    pending.pop(name)
    save('network-pending.json',pending)
    return dict(ip=target,message='Camera identity and address verified',reachable=True)

def network_view(name):
    ip=cams()[name]
    pending=read('network-pending.json',{}).get(name)
    out={'ip':ip,'interface':'wlan0','pending':pending is not None}
    try:
        d=network_read_at(ip,NETWORK_EP,camera_auth(ip))
        p=network_read_at(ip,NETWORK_EP+'/properties',camera_auth(ip))
        out.update({k:d.get(k) for k in NETWORK_KEYS})
        out['writable']=all(p.get(k+'Property',{}).get('mode')=='rw' for k in NETWORK_KEYS if k!='dhcp')
        out['dhcp_writable']=p.get('dhcpAutoAdaptProperty',{}).get('mode')=='rw' or p.get('dhcpProperty',{}).get('mode')=='rw'
    except Exception as e:out.update(writable=False,error=str(e))
    return out
def camera_address(value):
    ip=ipaddress.IPv4Address(value)
    if ip not in CAMNET or ip in (CAMNET.network_address,CAMNET.broadcast_address):
        raise ValueError('Address must be a usable host inside '+str(CAMNET))
    return str(ip)
def identity(d):
    serial=d.get('serialNumber')
    if not isinstance(serial,str) or not serial.strip():raise ValueError('Camera serial number unavailable; unsafe to change IP')
    return serial
def network_read_at(ip,path,auth,timeout=3):
    h={'Authorization':'Basic '+base64.b64encode(auth.encode()).decode()}
    with urllib.request.urlopen(urllib.request.Request('http://'+ip+path,headers=h),timeout=timeout) as r:return json.load(r)
def network_candidates(old,target,mac):
    candidates=[target,old] if target else [old]
    if mac and re.fullmatch('[0-9a-f:]{17}',mac,re.I):
        try:
            rows=subprocess.run(['ip','neigh','show'],capture_output=True,text=True,timeout=2).stdout
            for line in rows.splitlines():
                if 'lladdr '+mac.lower() in line.lower():candidates.append(line.split()[0])
        except Exception:pass
    out=[]
    for v in candidates:
        try:v=camera_address(v)
        except (ValueError,TypeError):continue
        if v not in out:out.append(v)
    return out
def network_match(name,ip,auth,pending):
    if ip in [v for k,v in cams().items() if k!=name]:return None
    try:
        if identity(network_read_at(ip,DEVICE_EP,auth))!=pending['serial']:return None
        return network_read_at(ip,NETWORK_EP,auth)
    except Exception:return None
def rebind_network(name,old,ip,auth,pending,actual):
    if ip!=old:
        # Keep old credentials until the new identity is verified and address updated.
        user,password=auth.split(':',1)
        save_camera_auth(ip,user,password)
        doc=read('cameras.json',{});doc['cameras'][name]=ip;save('cameras.json',doc)
        bump(name)
        creds=read('camera-auth.json',{})
        if old in creds:
            del creds[old];save('camera-auth.json',creds)
    expected=pending['expected']
    confirmed=all(actual.get(k)==v for k,v in expected.items()) and (not pending['target'] or ip==pending['target'])
    entries=read('network-pending.json',{});entries.pop(name,None);save('network-pending.json',entries)
    return {'ip':ip,'verified':confirmed,'reachable':True,'addressingType':actual.get('addressingType'),'dhcp':actual.get('dhcp'),'message':'Camera reconnected; settings verified' if confirmed else 'Camera reconnected, but firmware did not confirm every requested setting'}
def apply_network(name,data):
    old=cams()[name]
    if not isinstance(data,dict) or data.get('mode') not in ('dhcp','static'):raise ValueError('Choose DHCP or Static IP')
    if read('network-pending.json',{}).get(name):raise ValueError('Reconnect the pending camera before changing its settings again')
    mode=data['mode'];target=None
    if mode=='static':
        if set(data)!={'mode','ip','netmask','gateway'}:raise ValueError('Static address, netmask and gateway required')
        target=camera_address(data['ip'])
        mask=ipaddress.IPv4Network('0.0.0.0/'+data['netmask']).netmask
        if str(mask)!=data['netmask']:raise ValueError('Enter a dotted-decimal netmask')
        subnet=ipaddress.IPv4Network(target+'/'+str(mask),strict=False)
        gw=ipaddress.IPv4Address(data['gateway'])
        if gw not in subnet or gw in (subnet.network_address,subnet.broadcast_address,ipaddress.IPv4Address(target)) or ipaddress.IPv4Address(target) in (subnet.network_address,subnet.broadcast_address):raise ValueError('Invalid gateway or host address for subnet')
        if target in [v for k,v in cams().items() if k!=name]:raise ValueError('IP address already assigned to another registered camera')
        if target!=old:
            # Refuse addresses already observed in use, including non-camera hosts.
            r=subprocess.run(['ping','-n','-c','1','-W','1',target],capture_output=True,timeout=3)
            neigh=subprocess.run(['ip','neigh','show',target],capture_output=True,text=True,timeout=2).stdout
            if r.returncode==0 or re.search(r'lladdr [0-9a-f:]{17}',neigh,re.I):raise ValueError('IP address appears occupied')
        expected={'addressingType':'static','dhcp':False,'staticIP':target,'staticNetmask':str(mask),'staticGateway':str(gw)}
    else:
        if set(data)!={'mode'}:raise ValueError('Unexpected DHCP parameters')
        expected={'addressingType':'dynamic','dhcp':True}
    cfg=get(old,NETWORK_EP);props=get(old,NETWORK_EP+'/properties')
    for key,value in expected.items():
        p=props.get(key+'Property',props.get('dhcpAutoAdaptProperty',{}) if key=='dhcp' else {})
        if p.get('mode')!='rw' or ('opt' in p and value not in p['opt']):raise ValueError(key+' not supported by camera')
    info=get(old,DEVICE_EP);auth=camera_auth(old)
    pending={'serial':identity(info),'mac':info.get('wirelessMacAddress') or info.get('macAddress'),'expected':expected,'target':target}
    entries=read('network-pending.json',{});entries[name]=pending;save('network-pending.json',entries)
    # Address changes can sever the HTTP connection before the PUT response arrives.
    sent_error=None
    if any(cfg.get(k)!=v for k,v in expected.items()):
        try:
            with request(old,NETWORK_EP,'PUT',json.dumps({**cfg,**expected}).encode(),timeout=8) as r:r.read(4096)
        except Exception as e:sent_error=str(e)
    for delay in (0,2,4,6,8,10,10,10,10,10):
        time.sleep(delay)
        for ip in network_candidates(old,target,pending['mac']):
            actual=network_match(name,ip,auth,pending)
            if actual is not None:
                if (all(actual.get(k)==v for k,v in expected.items()) and (not target or ip==target)) or (target and ip==target) or (ip!=old and not target):
                    result=rebind_network(name,old,ip,auth,pending,actual)
                    if sent_error:result['write_note']=sent_error
                    return result
    return {'ip':old,'verified':False,'reachable':False,'pending':True,'message':'Camera did not reconnect at a verified address. Find its new IP and use Reconnect below; registration is unchanged.'}
def reconnect_network(name,data):
    if not isinstance(data,dict) or set(data)!={'ip'}:raise ValueError('New address required')
    ip=camera_address(data['ip']);old=cams()[name]
    pending=read('network-pending.json',{}).get(name)
    if not pending:raise ValueError('No pending network change')
    auth=camera_auth(old);actual=network_match(name,ip,auth,pending)
    if actual is None:raise ValueError('Camera at that address could not be verified as the same device')
    return rebind_network(name,old,ip,auth,pending,actual)

def ntp_offset(clock):
    ntp=clock.get('ntp',{})
    if not ntp.get('ntpEnabled'):return {'state':'disabled'}
    server=ntp.get('ntpServerDomain','')
    if not server:return {'state':'no server'}
    try:
        camera_time=datetime.datetime.fromisoformat(clock['localTime']).timestamp()
        begin=time.monotonic()
        wire=bytearray(48);wire[0]=0x23
        t=time.time()+2208988800
        struct.pack_into('!II',wire,40,int(t),int((t%1)*2**32))
        infos=socket.getaddrinfo(server,123,type=socket.SOCK_DGRAM)
        family,kind,proto,_,addr=infos[0]
        with socket.socket(family,kind,proto) as sock:
            sock.settimeout(2.5);sock.connect(addr);sock.send(wire);resp=sock.recv(512)
        if len(resp)<48 or resp[0]&7!=4 or resp[0]>>6==3 or not 1<=resp[1]<=15 or resp[24:32]!=wire[40:48]:raise ValueError('Invalid NTP reply')
        sec,frac=struct.unpack_from('!II',resp,40)
        delta=round(camera_time+(time.monotonic()-begin)-(sec+frac/2**32-2208988800),1)
        return {'state':'clock matches NTP' if abs(delta)<=5 else 'clock differs from NTP','offset_seconds':delta}
    except Exception:return {'state':'server not reachable from gateway; synchronization unverified'}
def sdk_timezone(ip,zone):
    ep='/NetSDK/System/time'
    # Firmware accepts a scalar at the property path; parent partial PUT may
    # return 200 without changing anything.
    put(ip,ep+'/timeZone',zone)
    if get(ip,ep).get('timeZone')!=zone:raise ValueError('Camera timezone not confirmed.')

CLOCK_SYNC_INTERVAL=24*60*60
CLOCK_PENDING_INTERVAL=60*60

def clock_check_due(last,now,interval=CLOCK_SYNC_INTERVAL):
    return type(last) not in (int,float) or not -1e12<last<1e12 or last>now+60 or now-last>=interval

def clock_sync_mode(name,mode=None,write=False):
    with LOCK:
        cfg=read('panel-settings.json',{});modes=cfg.get('recorder_clock_sync',{})
        if not isinstance(modes,dict):modes={}
        if not write:return modes.get(name)
        checked=cfg.get('recorder_clock_checked',{})
        if not isinstance(checked,dict):checked={}
        if mode in ('native','managed','pending'):
            modes[name]=mode;checked[name]=time.time()
        else:
            modes.pop(name,None);checked.pop(name,None)
        cfg['recorder_clock_sync']=modes;cfg['recorder_clock_checked']=checked;save('panel-settings.json',cfg)

def claim_clock_check(name,mode,now):
    # Persist an attempt before contacting the camera: even an unavailable
    # camera won't be polled every five minutes. Manual sync remains immediate.
    with LOCK:
        cfg=read('panel-settings.json',{})
        modes=cfg.get('recorder_clock_sync',{})
        if not isinstance(modes,dict) or modes.get(name)!=mode:return False
        checked=cfg.get('recorder_clock_checked',{})
        if not isinstance(checked,dict):checked={}
        if not clock_check_due(checked.get(name),now,CLOCK_PENDING_INTERVAL if mode=='pending' else CLOCK_SYNC_INTERVAL):return False
        checked[name]=now;cfg['recorder_clock_checked']=checked;save('panel-settings.json',cfg)
        return True

def camera_ntp_status(name,ip,clock):
    result=recorder_ntp.camera_status(ip,clock)
    mode=clock_sync_mode(name)
    if result['enabled']:result['mode']='native'
    elif mode=='managed' and not clock.get('ntp',{}).get('ntpEnabled'):
        result.update(enabled=True,mode='managed')
    elif mode=='pending':result['mode']='pending'
    elif clock.get('ntp',{}).get('ntpEnabled'):result['mode']='custom'
    else:result['mode']='off'
    result['desired']=result['enabled'] or result['mode']=='pending'
    return result

def apply_ntp(ip,data):
    host=data['server'];tz=data['timezone']
    if not recorder_ntp.valid_upstream(host) or len(host)>64:raise ValueError('Invalid NTP host')
    ep='/NetSDK/System/time';cfg=get(ip,ep);props=get(ip,ep+'/properties')
    if tz not in props['timeZoneProperty']['opt']:raise ValueError('Unsupported timezone')
    # Update only writable configuration, do not send stale RTC/time.
    if cfg.get('timeZone')!=tz:sdk_timezone(ip,tz)
    put(ip,ep+'/ntp',{'ntpEnabled':True,'ntpServerDomain':host})
    out=get(ip,ep)
    if out.get('timeZone')!=tz or out.get('ntp',{}).get('ntpEnabled') is not True or out['ntp'].get('ntpServerDomain')!=host:raise ValueError('NTP configuration not confirmed')
    return {'configured':True,'time':out.get('localTime'),'verification':ntp_offset(out)}
def configure_recorder_ntp(name,ip,enabled):
    if type(enabled) is not bool:raise ValueError('Choose an NTP state.')
    if not enabled and clock_sync_mode(name)=='pending':
        clock_sync_mode(name,write=True)
        return {'recorderNtp':{'enabled':False,'desired':False,'mode':'off'},
                'message':'Pending recorder synchronization cancelled; camera unchanged.'}
    addr=recorder_ntp.camera_address(ip)
    if enabled and not recorder_ntp.probe(addr)['ready']:raise ValueError('Recorder NTP server is unavailable or not synchronized.')
    if protocol(name)=='onvif':
        client=registered_onvif(name,ip);current=client.time_info()
        if not enabled and not recorder_ntp.camera_status(ip,current)['enabled']:
            clock_sync_mode(name,write=True);return current
        out=client.clock_update(addr if enabled else None)
        clock_sync_mode(name,'native' if enabled else None,write=True)
        out['recorderNtp']=camera_ntp_status(name,ip,out);return out
    sdk_only(name);ep='/NetSDK/System/time';current=get(ip,ep)
    if not enabled:
        if current.get('ntp',{}).get('ntpServerDomain')==addr and current.get('ntp',{}).get('ntpEnabled'):
            put(ip,ep+'/ntp',{'ntpEnabled':False,'ntpServerDomain':addr})
        out=get(ip,ep)
        if recorder_ntp.camera_status(ip,out)['enabled']:raise ValueError('Recorder NTP disable not confirmed.')
        clock_sync_mode(name,write=True)
    else:
        zone,offset=recorder_ntp.recorder_zone()
        try:clock_diff=abs(datetime.datetime.fromisoformat(current['localTime']).timestamp()-time.time())
        except (KeyError,ValueError,TypeError):clock_diff=999
        if not current.get('ntp',{}).get('ntpEnabled') and (current.get('timeZone')!=zone or clock_diff>5):
            sync_browser(ip,{'timestamp':time.time()*1000,'offset':offset,'_received':time.monotonic()})
        try:
            apply_ntp(ip,{'server':addr,'timezone':zone})
            out=get(ip,ep);clock_sync_mode(name,'native',write=True)
        except ValueError as e:
            if str(e)!='NTP configuration not confirmed':raise
            # Some NetSDK firmware returns OK for NTP but ignores it. Never
            # declare native NTP enabled without readback. Keep verified time
            # synchronized from the recorder through periodic scalar updates.
            out=get(ip,ep)
            if out.get('ntp',{}).get('ntpEnabled') or abs(datetime.datetime.fromisoformat(out['localTime']).timestamp()-time.time())>30:raise
            clock_sync_mode(name,'managed',write=True)
    out['verification']=ntp_offset(out);out['recorderNtp']=camera_ntp_status(name,ip,out)
    if out['recorderNtp']['mode']=='managed':
        out['verification']={'state':'recorder-managed clock sync','offset_seconds':round(datetime.datetime.fromisoformat(out['localTime']).timestamp()-time.time(),1)}
    return out

def default_camera_clock(name,ip,preference='automatic'):
    """New camera only; registration succeeds even if NTP is unavailable.

    Automatic legacy callers preserve a working custom setting. The registration
    UI explicitly opts into Eagle NVR by default and permits keeping the camera
    unchanged. Unsupported RTSP-only devices are never written.
    """
    if preference not in ('automatic','recorder','preserve'):
        raise ValueError('Invalid camera time synchronization preference.')
    kind=protocol(name)
    if preference=='preserve':return {'mode':'preserved'}
    if kind not in ('onvif','netsdk'):return {'mode':'unsupported'}
    if preference=='automatic':
        try:
            current=registered_onvif(name,ip).time_info() if kind=='onvif' else get(ip,'/NetSDK/System/time')
            cfg=current.get('ntp',{})
            if cfg.get('ntpEnabled') and cfg.get('ntpServerDomain')!=recorder_ntp.camera_address(ip):
                return {'mode':'custom'}
        except Exception:
            # Without readback do not overwrite an existing device config.
            return {'mode':'unverified'}
    try:
        result=configure_recorder_ntp(name,ip,True)
        return {'mode':result.get('recorderNtp',{}).get('mode','unverified')}
    except Exception:
        # Persist only the user's explicit recorder preference or verified
        # automatic default; retry at most hourly until the recorder is ready.
        try:clock_sync_mode(name,'pending',write=True)
        except Exception:return {'mode':'unverified'}
        return {'mode':'pending'}

def sync_browser(ip,data):
    # Milliseconds since UTC epoch and browser UTC offset; each camera receives
    # the same instant adjusted for time elapsed since the request began.
    stamp=data['timestamp'];offset=data['offset']
    if type(stamp) not in (int,float) or type(offset)!=int or not -720<=offset<=780:raise ValueError('Invalid browser clock')
    if not 946684800000<=stamp<=4102444800000:raise ValueError('Browser date outside supported range')
    hh,mm=divmod(abs(offset),60);tz='GMT'+(('+' if offset>=0 else '-')+f'{hh:02}:{mm:02}' if offset else '')
    ep='/NetSDK/System/time';cfg=get(ip,ep);props=get(ip,ep+'/properties')
    if tz not in props['timeZoneProperty']['opt']:raise ValueError('Browser UTC offset unsupported by camera')
    if cfg.get('timeZone')!=tz:sdk_timezone(ip,tz)
    if cfg.get('ntp',{}).get('ntpEnabled'):
        put(ip,ep+'/ntp',{'ntpEnabled':False,'ntpServerDomain':cfg['ntp'].get('ntpServerDomain','')})
    instant=stamp/1000+max(0,time.monotonic()-data['_received'])
    target=datetime.datetime.fromtimestamp(instant,datetime.timezone(datetime.timedelta(minutes=offset)))
    put(ip,ep+'/localTime',target.isoformat(timespec='seconds'))
    out=get(ip,ep)
    actual=datetime.datetime.fromisoformat(out['localTime'])
    if out.get('ntp',{}).get('ntpEnabled') or out.get('timeZone')!=tz or abs(actual.timestamp()-target.timestamp())>30:raise ValueError('Clock or NTP state not confirmed')
    return {'time':out['localTime'],'ntpEnabled':False}
def selection(names,*,limit=16):
    db=cams()
    if not isinstance(names,list) or not 1<=len(names)<=limit or any(not isinstance(n,str) or n not in db for n in names) or len(set(names))!=len(names):raise ValueError(f'Select 1–{limit} distinct registered cameras')
    return {n:db[n] for n in names}
def batch(target,fn):
    selected=selection(target) if isinstance(target,list) else (cams() if target=='all' else {target:cams()[target]})
    result={}
    for n,ip in selected.items():
        try:result[n]={'ok':True,'result':fn(n,ip)}
        except Exception as e:result[n]={'ok':False,'error':str(e)}
        if len(selected)>1:time.sleep(.5)
    return result
WIRELESS_CACHE={}
WIRELESS_LOCK=threading.Lock()
def signal_bars(dbm):
    if type(dbm) not in (int,float) or not -120<=dbm<0:return None
    return 4 if dbm>=-55 else 3 if dbm>=-67 else 2 if dbm>=-75 else 1
def reported_rssi(value):
    # Only an explicitly named RSSI or dBm field is a physical measurement.
    if isinstance(value,dict):
        for k,v in value.items():
            key=re.sub(r'[^a-z0-9]','',k.lower())
            if key in ('rssi','rssidbm','signaldbm','wifirssi','wirelessrssi','wifisignaldbm','signalstrengthdbm','stationsignal'):
                if isinstance(v,str):
                    m=re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*(?:dBm)?\s*',v,re.I)
                    if m:v=float(m.group(1))
                if signal_bars(v) is not None:return v
        for v in value.values():
            found=reported_rssi(v)
            if found is not None:return found
    elif isinstance(value,list):
        for v in value:
            found=reported_rssi(v)
            if found is not None:return found
    return None
def camera_wireless(ip):
    with WIRELESS_LOCK:cached=WIRELESS_CACHE.get(ip)
    if cached and time.monotonic()-cached[0]<15:return cached[1]
    result={'ssid':None,'rssi':None,'signal_state':'camera_unreachable'}
    for path in ('/NetSDK/Network/interface/4/wireless','/NetSDK/Network/wireless/stationSignal','/NetSDK/Network/wireless/status'):
        try:
            with request(ip,path,timeout=4) as r:d=json.load(r)
            result['signal_state']='camera_no_rssi'
            if isinstance(d,dict):
                station=d.get('stationMode',{})
                if isinstance(station,dict):result['ssid']=station.get('wirelessApEssId') or result['ssid']
            rssi=reported_rssi(d)
            if path.endswith('/stationSignal') and rssi is None:
                raw=d.get('stationSignal',d.get('signal')) if isinstance(d,dict) else d
                if isinstance(raw,str):
                    m=re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*(?:dBm)?\s*',raw,re.I)
                    if m:raw=float(m.group(1))
                if signal_bars(raw) is not None:rssi=raw
                elif type(raw) in (int,float):result['station_signal_raw']=raw
            if rssi is not None:result['rssi']=rssi;result['signal_state']='ok';break
        except Exception:pass
    result['bars']=signal_bars(result['rssi'])
    with WIRELESS_LOCK:WIRELESS_CACHE[ip]=(time.monotonic(),result)
    return result
LINK_CACHE={}
def legacy_medium(ip,mac):
    previous=LINK_CACHE.get(ip)
    if previous and previous[0]==mac and time.monotonic()<previous[1]:return previous[2]
    try:kind=commission.sdk_medium(network_read_at(ip,DEVICE_EP,camera_auth(ip),timeout=2),mac)
    except Exception:kind='unknown'
    LINK_CACHE[ip]=(mac,time.monotonic()+180,kind)
    return kind

def status_snapshot():
    """Fast local recorder state; never ping or open a camera connection."""
    external=read('stream-sources.json',{})
    identities=read('cameras.json',{}).get('identities',{})
    paused=set(eagle_state.policy()['paused'])
    health=eagle_state.status()
    alerts=health.get('signal_alerts',{});tamper=health.get('tamper_alerts',{})
    result={}
    for n,ip in cams().items():
        info=identities.get(n,{})
        row={'ip':ip,'protocol':info.get('protocol','rtsp' if n in external else 'netsdk'),'paused':n in paused}
        if n in paused:
            row.update(signal_state='paused',main={'state':'paused'},sub={'state':'paused'})
        else:
            row.update(medium=info.get('medium','unknown'),telemetry_pending=True,signal_state='checking',
                       main=stream_status(n+'_main'),sub=stream_status(n+'_sub'),
                       signal_alarm=alerts.get(n),tamper_alarm=tamper.get(n))
        result[n]=row
    return result

def status():
    external=read('stream-sources.json',{})
    identities=read('cameras.json',{}).get('identities',{})
    from eagle import state
    policy=state.policy();health=state.status()
    paused=set(policy['paused']);alerts=health.get('signal_alerts',{});tamper=health.get('tamper_alerts',{})
    def one(item):
        n,ip=item
        if n in paused:
            return n,{'protocol':identities.get(n,{}).get('protocol','rtsp' if n in external else 'netsdk'),'ip':ip,'paused':True,'signal_state':'paused','main':{'state':'paused'},'sub':{'state':'paused'}}
        try:
            p=subprocess.run(['ping','-n','-c','1','-W','2',ip],capture_output=True,text=True,timeout=3)
            m=re.search(r'time[=<]([\d.]+)',p.stdout);lat=float(m.group(1)) if m else None
        except Exception:lat=None
        try:
            out=subprocess.run(['ip','neigh','show',ip],capture_output=True,text=True,timeout=2).stdout
            m=re.search(r'lladdr ([0-9a-f:]{17})',out,re.I);mac=m.group(1).lower() if m else None
        except Exception:mac=None
        info=identities.get(n,{})
        medium=info.get('medium','unknown')
        if mac and info.get('mac') and info.get('mac')!=mac:medium='unknown'
        wireless={'ssid':None,'rssi':None,'bars':None,'signal_state':'ok' if medium=='ethernet' else 'camera_no_rssi'} if n in external or medium=='ethernet' else camera_wireless(ip)
        if wireless.get('rssi') is not None:medium='wifi'
        if medium=='unknown' and mac and n not in external:
            medium=legacy_medium(ip,mac)
        if medium=='ethernet':wireless.update(ssid=None,rssi=None,bars=None,signal_state='ok')
        wireless['medium']=medium
        return n,{'protocol':info.get('protocol','rtsp' if n in external else 'netsdk'),'ip':ip,'ping_ms':lat,'mac':mac,**wireless,'main':stream_status(n+'_main'),'sub':stream_status(n+'_sub'),'paused':False,'signal_alarm':alerts.get(n),'tamper_alarm':tamper.get(n)}
    with ThreadPoolExecutor(max_workers=8) as ex:return dict(ex.map(one,cams().items()))
def add(ip,user,password,options=None):
    ip=camera_address(ip)
    validate_credentials(user,password)
    options=options or {}
    time_preference=options.get('time_sync','automatic')
    if time_preference not in ('automatic','recorder','preserve'):raise ValueError('Invalid camera time synchronization preference.')
    dev,primary=link.interface(CAMNET)
    if ip in link.local_ips():raise ValueError('Choose the camera address, not the recorder.')
    peers=link.neighbors(dev)
    mac=link.normalize(options.get('mac'))
    item={}
    if mac:
        item=commission.selected(ip,mac)
        link.verify(dev,ip,mac)
    else:
        try:
            answers=link.scan(dev,[ip]).get(ip,set())
            if len(answers)>1:raise ValueError('Multiple devices claim this IP.')
            mac=next(iter(answers),peers.get(ip,''))
        except ValueError as exc:
            if 'ARP unavailable' not in str(exc):raise
            mac=peers.get(ip,'')
    commission.denied(ip,mac,peers)
    protocol=options.get('protocol','netsdk')
    if protocol=='auto' and not item:raise ValueError('Search first or choose the camera protocol.')
    if protocol in ('auto','onvif','netsdk'):protocol=commission.choose(item,protocol)
    serial=item.get('serial','')
    medium=options.get('medium','auto')
    if medium not in ('auto','wifi','ethernet'):raise ValueError('Invalid connection type.')
    if medium=='auto':medium=item.get('medium','unknown')
    streams=None
    if protocol=='netsdk':
        conn=link.Connection(dev,primary,ip,mac)
        for ch in ('101','102'):
            if 'frameRate' not in commission.sdk(conn,'/NetSDK/Video/encode/channel/'+ch,(user,password),timeout=8):
                raise ValueError('NetSDK video settings unavailable.')
    else:
        from universal import urls,verify_streams
        spec={**options,'protocol':protocol,'username':user,'password':password}
        if protocol=='onvif':
            if not mac:raise ValueError('Camera MAC unavailable. Search again.')
            port=int(options.get('port') or 80)
            ep=item.get('endpoint',(port,'/onvif/device_service'))
            client=onvif.Camera(link.Connection(dev,primary,ip,mac),ep,(user,password))
            info=client.info()
            if serial and info['serial']!=serial:raise ValueError('Camera serial changed. Search again.')
            serial=info['serial']
            if medium=='unknown':
                try:medium=onvif.interface_kind(client.adapter())
                except (ValueError,OSError):pass
            spec={**spec,'main':'','sub':'',**client.streams()}
        streams=urls(ip,spec)
        info=verify_streams(streams)
    if mac:link.verify(dev,ip,mac)
    doc=read('cameras.json',{'cameras':{}})
    channels=doc['cameras']
    existing=doc.setdefault('identities',{})
    if serial and any(v.get('serial')==serial for n,v in existing.items() if n in channels):
        raise ValueError('Camera serial already registered.')
    name='cam'+str(max([int(k[3:]) for k in set(channels)|set(doc.get('retired',{})) if re.fullmatch(r'cam[0-9]+',k)]+[0])+1)
    if streams:
        from universal import store
        store(name,streams,info)
    else:save_camera_auth(ip,user,password)
    channels[name]=ip
    existing[name]={'medium':medium,'mac':mac,'protocol':protocol,'serial':serial}
    if protocol=='onvif':existing[name]['endpoint']=ep
    save('cameras.json',doc)
    commission.CACHE.pop((ip,mac),None)
    try:clock=default_camera_clock(name,ip,time_preference)
    except Exception:clock={'mode':'unverified'}
    return {'name':name,'ip':ip,'protocol':protocol,'time_sync':clock}

def remove_camera(data):
    from eagle import state,diagnostics
    name=data.get('camera')
    doc=read('cameras.json',{'cameras':{}})
    channels=doc['cameras']
    if not isinstance(name,str) or name not in channels or data.get('confirmed') is not True or channels[name]!=data.get('ip'):
        raise ValueError('Confirm the registered camera again.')
    ip=channels[name]
    # Stop recording/detection before unregistering the path. Reserve the old
    # channel ID so an unrelated new camera cannot inherit the archived footage.
    cfg=state.policy()
    for field in ('record','detect','disabled','paused'):
        cfg[field]=[n for n in cfg[field] if n!=name]
    for field in ('recording_modes','schedules','motion_masks','motion_sensitivity_by_camera'):cfg[field].pop(name,None)
    state.validate(cfg,channels)
    save('eagle.json',cfg)
    doc.setdefault('retired',{})[name]={'ip':ip,'removed':int(time.time())}
    channels.pop(name)
    doc.setdefault('identities',{}).pop(name,None)
    save('cameras.json',doc)
    for filename in ('stream-sources.json','stream-source-info.json','network-pending.json'):
        records=read(filename,{})
        if name in records:records.pop(name);save(filename,records)
    if ip not in channels.values():
        records=read('camera-auth.json',{})
        if ip in records:records.pop(ip);save('camera-auth.json',records)
    settings=read('panel-settings.json',{})
    label=settings.get('channel_names',{}).pop(name,None)
    if name in settings.get('overlays',{}) or label is not None:
        settings.get('overlays',{}).pop(name,None);save('panel-settings.json',settings)
    clock_sync_mode(name,write=True)
    diagnostics.log(name,'camera_removed','Archived video retained')
    return dict(ok=True,cameras=channels)


def configure_discovered(data):
    validate_credentials(data['username'],data['password'])
    if not commission.GATE.acquire(blocking=False):raise ValueError('Wait for the current search to finish.')
    try:return commission.configure(data,CAMNET,add)
    finally:commission.GATE.release()

def discover_cameras():
    return commission.discover(CAMNET,LOCK)

def stop_preview_process(p):
    if p is None:return
    try:
        if p.poll() is None:p.terminate()
        try:p.wait(2)
        except subprocess.TimeoutExpired:p.kill();p.wait()
    finally:
        if p.stdout:p.stdout.close()

def preview_process(name,stream,fps,multipart=False):
    """Gate H265 at a keyframe using stream copy, then decode complete HEVC AUs."""
    url=local_url(name+'_'+stream)
    base=['ffmpeg','-nostdin','-loglevel','error']
    upstream=None
    try:
        if stream=='main' and name not in read('stream-sources.json',{}):
            # FFmpeg's stream-copy muxer skips non-keyframes at the start of a
            # new RTSP reader. Starting the native HEVC decoder from that clean
            # bitstream prevents gray reference-concealment frames.
            upstream=subprocess.Popen(base+['-rtsp_transport','tcp','-i',url,'-map','0:v:0','-c:v','copy','-f','hevc','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
            inp=['-f','hevc','-i','pipe:0']
        else:inp=['-rtsp_transport','tcp','-i',url]
        out=['-an','-vf',f"fps={fps}",'-c:v','mjpeg','-threads','1','-q:v','4']
        out+=['-f','mpjpeg','-boundary_tag','frame','pipe:1'] if multipart else ['-f','image2pipe','pipe:1']
        decoder=subprocess.Popen(base+['-threads','1','-filter_threads','1']+inp+out,stdin=upstream.stdout if upstream else subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
        if upstream:upstream.stdout.close()
        return decoder,upstream
    except Exception:
        stop_preview_process(upstream)
        raise

def monitor_destination(value):
    """Allow only a local root deep link with one known-form camera/profile."""
    try:
        if not isinstance(value,str) or len(value)>200:return '/'
        u=urllib.parse.urlsplit(value)
        if u.scheme or u.netloc or u.path!='/' or u.fragment:return '/'
        q=urllib.parse.parse_qs(u.query,strict_parsing=True,max_num_fields=2)
        if q=={'perf':['1']}:return '/?perf=1'
        if set(q)!={'camera','stream'} or any(len(v)!=1 for v in q.values()):return '/'
        cam,mode=q['camera'][0],q['stream'][0]
        if not re.fullmatch(r'cam[1-9][0-9]{0,5}',cam) or mode not in ('main','sub'):return '/'
        return '/?'+urllib.parse.urlencode({'camera':cam,'stream':mode})
    except (ValueError,TypeError):return '/'

def login_destination(path):
    dest=monitor_destination(path)
    return '/login' if dest=='/' else '/login?'+urllib.parse.urlencode({'next':dest})

AUTH_FAILURES={}
AUTH_LOCK=threading.Lock()
class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup();self.connection.settimeout(20)
    def send_data(self,status,body,ctype='application/json'):
        self.send_response(status)
        if hasattr(self,'csp_nonce'):
            host=self.headers.get('Host','')
            ws_source=' wss://'+host if re.fullmatch(r'[A-Za-z0-9.-]+(?::[0-9]{1,5})?',host) else ''
            self.send_header('Content-Security-Policy',
                "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; "
                "form-action 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'nonce-"+self.csp_nonce+"'; connect-src 'self'"+ws_source)
            self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Type',ctype);self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def reply(self,data,status=200):self.send_data(status,json.dumps(data).encode())
    def browser_redirect(self,where,token=None,remember=False):
        self.send_response(303)
        # Missing cookie on a cross-site navigation is not a logout.
        # Only a successful login or explicit logout may change the session cookie.
        if token is not None:session.headers(self,token,remember)
        self.send_header('Location',where)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length','0')
        self.end_headers()
    def login_page(self,error=False,destination="/"):
        if not isinstance(self.connection,ssl.SSLSocket):return self.reply({'error':'Use HTTPS'},403)
        if not self.allowed_network():return self.reply({'error':'Forbidden network'},403)
        notice='<p role="alert">Sign-in failed. Check your username and password.</p>' if error else ''
        page="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eagle AI NVR · Sign in</title><style>body{margin:0;background:#edf2f7;font:15px system-ui;color:#20334c;min-height:100vh;display:grid;place-items:center}form{max-width:360px;width:calc(100% - 48px);box-sizing:border-box;background:white;padding:30px;border:1px solid #d6e0ec;border-radius:12px;box-shadow:0 12px 40px #16355310}img{width:64px;height:64px}h1{font-size:23px;margin:12px 0 24px}label{display:block;margin:16px 0}input,button{box-sizing:border-box;width:100%;padding:12px;border:1px solid #aab8c9;border-radius:6px;margin-top:6px;font:inherit}button{background:#1267b5;color:white;border:0;font-weight:600}p{color:#b42318}.remember{display:flex;align-items:center;gap:8px}.remember input{width:auto;margin:0;accent-color:#1267b5}</style>
<form method="post" action="/login"><img src="/eagle.svg" alt=""><h1>Eagle AI NVR</h1>"""+notice+"""
<label>Username<input name="username" required autocomplete="username" autofocus></label><label>Password<input type="password" name="password" required autocomplete="current-password"></label><label class="remember"><input type="checkbox" name="remember" value="1"> Remember me</label><button>Sign in</button></form></html>"""
        dest=monitor_destination(destination)
        if dest!='/':page=page.replace('</form>','<input type="hidden" name="next" value="'+escape(dest,quote=True)+'"></form>')
        if not error:
            # First-party request after an external navigation can recover a Strict
            # cookie without changing its attributes; a normal sign-in remains.
            resume="<script>fetch('/login',{credentials:'same-origin',redirect:'manual',cache:'no-store'}).then(r=>{if(r.type==='opaqueredirect'||r.status===303)location.replace("+json.dumps(dest)+")}).catch(()=>{});</script>"
            page=page.replace('</body>',resume+'</body>') if '</body>' in page else page.replace('</html>',resume+'</html>')
        self.send_data(401 if error else 200,page.encode(),'text/html; charset=utf-8')
    def allowed_network(self):
        addr=ipaddress.ip_address(self.client_address[0])
        return addr.is_loopback or addr in LAN
    def login(self):
        destination="/"
        try:
            webssh.origin(self,required=True)
            if not self.allowed_network():return self.reply({'error':'Forbidden network'},403)
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=16384:raise ValueError()
            fields=urllib.parse.parse_qs(self.rfile.read(size).decode(),max_num_fields=4)
            destination=monitor_destination(fields.get('next',['/'])[0])
            user,pw=fields['username'][0],fields['password'][0]
            key=self.client_address[0];now=time.monotonic()
            with AUTH_LOCK:
                start,count=AUTH_FAILURES.get(key,(now,0))
                if now-start>60:start,count=now,0
                if count>=10:return self.reply({'error':'Too many failed logins; retry later'},429)
            row=users().get(user)
            if row and row.get('enabled') and valid_user(user,pw):
                session.revoke(self)
                cap=None
                if row.get('linux') and row.get('role')=='admin' and linux_auth.available():
                    try:cap=linux_auth.call(user,pw,'issue-vlan',{})['token']
                    except (ValueError,KeyError):pass
                remember=fields.get('remember')==['1']
                return self.browser_redirect(destination,session.issue(user,row,cap,remember),remember)
            with AUTH_LOCK:AUTH_FAILURES[key]=(start,count+1)
        except (ValueError,KeyError,webssh.Problem):pass
        return self.login_page(True,destination)
    def auth(self):
        addr=ipaddress.ip_address(self.client_address[0])
        if not (addr.is_loopback or addr in LAN):self.reply({'error':'Forbidden network'},403);return False
        if isinstance(self.connection,ssl.SSLSocket):
            jar=session.cookies(self)
            entry=session.get(self,users())
            if entry:
                self.user,row=entry;self.role=row['role'];self.web_identity=webssh.identity(self.user,row)
                return True
            if session.BROWSER in jar or session.COOKIE in jar:
                return self.reply({'error':'Sign in again'},401) or False
        key=str(addr);now=time.monotonic()
        with AUTH_LOCK:
            for k,v in list(AUTH_FAILURES.items()):
                if now-v[0]>60:AUTH_FAILURES.pop(k,None)
            blocked=AUTH_FAILURES.get(key,(now,0))[1]>=10
        if blocked:self.reply({'error':'Too many failed logins; retry later'},429);return False
        try:
            scheme,token=self.headers.get('Authorization','').split(' ',1)
            if len(token)>6144:raise ValueError('Invalid authorization')
            user,pw=base64.b64decode(token,validate=True).decode().split(':',1)
            row=users().get(user)
            if scheme.lower()=='basic' and row and row['enabled'] and (not row.get('linux') or isinstance(self.connection,ssl.SSLSocket)) and valid_user(user,pw):
                self.user=user;self.role=row['role'];self.web_identity=webssh.identity(user,row)
                return True
        except Exception:pass
        if self.headers.get('Authorization'):
            with AUTH_LOCK:
                start,count=AUTH_FAILURES.get(key,(now,0));AUTH_FAILURES[key]=(start,count+1)
        self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Eagle AI NVR"');self.send_header('Content-Length','0');self.end_headers();return False
    def live(self,name,stream):
        from eagle import state
        if name in state.policy()['paused']:return self.reply({'error':'Camera paused'},409)
        if not reserve_previews(1):return self.reply({'error':'Preview limit reached'},503)
        p=upstream=None
        try:
            p,upstream=preview_process(name,stream,8,True)
            self.connection.settimeout(15)
            self.send_response(200);self.send_header('Content-Type','multipart/x-mixed-replace; boundary=frame');self.send_header('Cache-Control','no-store');self.end_headers()
            # Bound sessions to recycle disconnected/stalled viewers.
            import select
            end=time.monotonic()+300
            while time.monotonic()<end and select.select([p.stdout],[],[],20)[0]:
                b=os.read(p.stdout.fileno(),65536)
                if not b:break
                self.wfile.write(b);self.wfile.flush()
        except (OSError,TimeoutError):pass
        finally:
            stop_preview_process(p);stop_preview_process(upstream)
            release_previews(1)
    def live_audio(self,name,stream):
        from eagle import state
        if name in state.policy()['paused']:return self.reply({'error':'Camera paused'},409)
        if name not in cams():return self.reply({'error':'Unknown camera'},404)
        if not reserve_previews(1):return self.reply({'error':'Preview limit reached'},503)
        p=None
        try:
            p=subprocess.Popen(['ffmpeg','-nostdin','-loglevel','error','-rtsp_transport','tcp','-i',local_url(name+'_'+stream),'-map','0:a:0','-vn','-c:a','libmp3lame','-ar','16000','-b:a','32k','-f','mp3','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,start_new_session=True)
            import select
            if not select.select([p.stdout],[],[],12)[0]:return self.reply({'error':'Audio unavailable'},504)
            b=os.read(p.stdout.fileno(),4096)
            if not b:return self.reply({'error':'No audio track'},404)
            self.connection.settimeout(10)
            self.send_response(200);self.send_header('Content-Type','audio/mpeg');self.send_header('Cache-Control','no-store');self.end_headers()
            self.wfile.write(b);self.wfile.flush()
            while select.select([p.stdout],[],[],15)[0]:
                b=os.read(p.stdout.fileno(),4096)
                if not b:break
                self.wfile.write(b);self.wfile.flush()
        except (OSError,TimeoutError):pass
        finally:
            stop_preview_process(p);release_previews(1)
    def grid(self,names,stream):
        selection(names,limit=64)
        modes=stream if isinstance(stream,list) else [stream]*len(names)
        if len(modes)!=len(names) or any(m not in ('main','sub') for m in modes):return self.reply({'error':'Invalid stream'},400)
        if not reserve_previews(len(names)):return self.reply({'error':'Preview capacity temporarily occupied'},503)
        stop=threading.Event();lock=threading.Lock();frames={};procs={};workers=[]
        size=len(names)
        fps=8 if size<=2 else 5 if size<=4 else 3 if size<=16 else 1
        def worker(i,name):
            from eagle import state
            if name in state.policy()['paused']:return
            if stop.wait(i*min(.15,4/size)):return
            while not stop.is_set() and name not in state.policy()['paused']:
                p=upstream=None
                try:
                    p,upstream=preview_process(name,modes[i],fps)
                    with lock:procs[i]=[x for x in (p,upstream) if x]
                    buf=bytearray();last_read=time.monotonic()
                    while not stop.is_set():
                        import select
                        if not select.select([p.stdout],[],[],.5)[0]:
                            if time.monotonic()-last_read>=20:break
                            continue
                        last_read=time.monotonic()
                        b=os.read(p.stdout.fileno(),65536)
                        if not b:break
                        buf.extend(b)
                        while True:
                            start=buf.find(b'\xff\xd8')
                            if start<0:
                                if len(buf)>1:del buf[:-1]
                                break
                            if start:del buf[:start]
                            end=buf.find(b'\xff\xd9',2)
                            if end<0:
                                if len(buf)>12*1024*1024:buf.clear()
                                break
                            frame=bytes(buf[:end+2]);del buf[:end+2]
                            with lock:frames[i]=frame
                except OSError:pass
                finally:
                    stop_preview_process(p);stop_preview_process(upstream)
                    with lock:procs.pop(i,None)
                if stop.wait(3):break
        try:
            self.connection.settimeout(10)
            self.send_response(200);self.send_header('Content-Type','application/octet-stream');self.send_header('Cache-Control','no-store, no-transform');self.send_header('X-Accel-Buffering','no');self.send_header('Connection','close');self.end_headers()
            for i,name in enumerate(names):
                t=threading.Thread(target=worker,args=(i,name),daemon=True);t.start();workers.append(t)
            end=time.monotonic()+300;last=0
            while time.monotonic()<end:
                with lock:pending=list(frames.items());frames.clear()
                for i,frame in pending:self.wfile.write(struct.pack('!BI',i,len(frame))+frame)
                if pending or time.monotonic()-last>.5:
                    self.wfile.write(struct.pack('!BI',255,0));self.wfile.flush();last=time.monotonic()
                if stop.wait(.08):break
        except (OSError,TimeoutError):pass
        finally:
            stop.set()
            with lock:running=[p for group in procs.values() for p in group]
            for p in running:
                try:p.terminate()
                except OSError:pass
            for t in workers:t.join(timeout=3)
            release_previews(len(names))
            self.close_connection=True
    def https_gate(self):
        if isinstance(self.connection,ssl.SSLSocket):return True
        if self.path.startswith(('/api/webssh/', '/api/updates')):
            self.reply({'error':'HTTPS required'},403)
            return False
        port=getattr(self.server,'https_port',None)
        if not port:return True
        # Never challenge for Basic credentials on the cleartext listener when TLS is available.
        host=self.headers.get('Host','').split(':',1)[0]
        if self.command=='GET' and urllib.parse.urlsplit(self.path).path=='/' and re.fullmatch(r'[A-Za-z0-9.-]+',host):
            self.send_response(302)
            self.send_header('Location','https://'+host+(':'+str(port) if port!=443 else '')+'/')
            self.send_header('Content-Length','0');self.end_headers()
        else:
            self.reply({'error':'Open the VMS over HTTPS'},403)
        return False
    def do_GET(self):
        if not self.https_gate():return
        if eagle.static(self,eagle.PUBLIC):return
        if setup_pending():return setup_page(self)
        if urllib.parse.urlsplit(self.path).path=='/login':
            try:destination=monitor_destination(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query,max_num_fields=1).get('next',['/'])[0])
            except (TypeError,ValueError):destination='/'
            if isinstance(self.connection,ssl.SSLSocket) and self.allowed_network() and session.get(self,users()):
                self.send_response(303);self.send_header('Location',destination);self.send_header('Cache-Control','no-store');self.send_header('Content-Length','0');self.end_headers();return
            return self.login_page(destination=destination)
        if urllib.parse.urlsplit(self.path).path=='/' and isinstance(self.connection,ssl.SSLSocket) and ('text/html' in self.headers.get('Accept','') or session.BROWSER in session.cookies(self)):
            if not session.get(self,users()):return self.browser_redirect(login_destination(self.path))
        if self.path==webssh.SOCKET_PATH:
            return webssh.upgrade(self,users,LAN)
        if not self.auth():return
        if eagle.static(self,eagle.ASSETS):return
        if self.path.startswith('/api/eagle/'):return eagle.dispatch(self,sys.modules[__name__])
        if self.path=='/api/updates/eagle':return eagle_releases.api(self,None,users)
        if self.path=='/api/updates':
            return updates.api(self,None,users)
        if self.path.startswith('/api/webssh/'):
            return webssh.api(self,self.path,None,users,LOCK)
        if self.path in ('/updates/updates.js','/updates/updates.css'):
            ctype='text/javascript' if self.path.endswith('.js') else 'text/css'
            return self.send_data(200,(ROOT/self.path[1:]).read_bytes(),ctype+'; charset=utf-8')
        if self.path.startswith('/webssh/'):
            return webssh.asset(self,self.path)
        try:
            path=urllib.parse.urlsplit(self.path).path
            if path=='/api/security/update-plan':
                if self.role!='admin':return self.reply({'error':'Forbidden'},403)
                from security_center import update_plan
                return self.reply(update_plan(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('package',[''])[0]))
            if path=='/api/security':
                if self.role!='admin':return self.reply({'error':'Forbidden'},403)
                from security_center import report
                return self.reply(report(isinstance(self.connection,ssl.SSLSocket)))
            if path=='/api/users':
                if self.role!='admin':return self.reply({'error':'Forbidden'},403)
                return self.reply(public_users())
            if self.role!='admin':
                allowed=path in ('/','/api/cameras','/api/grid','/api/status','/api/panel','/api/stream-health') or bool(re.fullmatch(r'/api/cam[0-9]+/(?:live|audio)-(main|sub)',path))
                if self.role=='operator':allowed=allowed or bool(re.fullmatch(r'/api/cam[0-9]+/(main|sub|time|credentials|image|device|network|ptz)',path))
                if not allowed:return self.reply({'error':'Forbidden'},403)
            if path=='/':
                self.csp_nonce=secrets.token_urlsafe(24)
                body=(ROOT/'web.html').read_bytes().replace(b'__PANEL_NONCE__',self.csp_nonce.encode())
                return self.send_data(200,body,'text/html; charset=utf-8')
            audio=re.fullmatch(r'/api/(cam[0-9]+)/audio-(main|sub)',path)
            if audio:return self.live_audio(*audio.groups())
            if path=='/api/cameras':return self.reply(cams())
            if path=='/api/grid':
                q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query);modes=q['modes'][0].split(',') if 'modes' in q else q.get('stream',['sub'])[0];return self.grid(q.get('cams',[''])[0].split(','),modes)
            if path=='/api/status':
                brief=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('brief')==['1']
                return self.reply(status_snapshot() if brief else status())
            if path=='/api/stream-health':
                from eagle import state
                h=state.status()
                return self.reply({'online':h.get('online',False),'signal_alerts':h.get('signal_alerts',{})})
            if path=='/api/system/network':return self.reply(system_network())
            if path=='/api/system/ntp':
                if self.role!='admin':return self.reply({'error':'Forbidden'},403)
                return self.reply({**recorder_ntp.upstream(),**recorder_ntp.probe('127.0.0.1'),'can_configure':bool(users().get(self.user,{}).get('linux')) and linux_auth.available(),'configured':read('panel-settings.json',{}).get('ntp_upstream','')})
            if path=='/api/panel':return self.reply({'username':self.user,'role':self.role,'linux':bool(users().get(self.user,{}).get('linux')),'initialPassword':self.role=='admin' and self.user==read('panel-auth.json',{}).get('username') and (ROOT/'.web-password').exists(),'webrtc':webrtc_enabled(),'overlays':read('panel-settings.json',{}).get('overlays',{}),'channelNames':read('panel-settings.json',{}).get('channel_names',{}),'ntp':read('panel-settings.json',{}).get('ntp','')})
            m=re.fullmatch('/api/(cam[0-9]+)/(main|sub|time|credentials|image|device|network|live-main|live-sub|camera-osd|ptz)',path)
            if not m:return self.reply({'error':'Not found'},404)
            name,action=m.groups();ip=cams()[name]
            if action=='camera-osd':return self.reply(native_camera_osd(name,ip))
            if action=='ptz':return self.reply(camera_ptz(name,ip))
            if action.startswith('live-'):return self.live(name,action[5:])
            if action in ('main','sub') and protocol(name)=='onvif':
                return self.reply(registered_onvif(name,ip).video(action))
            if protocol(name)=='onvif':
                if action=='network' and name in read('network-pending.json',{}):
                    return self.reply(dict(ip=ip,addressingType='ONVIF',pending=True,writable=False))
                camera=registered_onvif(name,ip)
                if action=='device':return self.reply(camera.info())
                if action=='credentials':return self.reply(dict(username=camera.auth[0]))
                if action=='image':return self.reply(camera.imaging())
                if action=='time':
                    out=camera.time_info();out['recorderNtp']=camera_ntp_status(name,ip,out);return self.reply(out)
                if action=='network':
                    cfg=camera.network()
                    return self.reply(dict(ip=ip,addressingType='ONVIF',staticIP=ip,staticNetmask=cfg['netmask'],staticGateway=cfg['gateway'],writable=True,staticOnly=True,error='Choose a new static IP in the camera subnet. The camera may need a restart.'))
            sdk_only(name)
            if action=='credentials':return self.reply({'username':camera_auth(ip).split(':',1)[0]})
            if action=='image':return self.reply(image_data(ip))
            if action=='network':return self.reply(network_view(name))
            if action=='device':return self.reply(device_info(ip))
            if action=='time':
                out=get(ip,'/NetSDK/System/time');out['verification']=ntp_offset(out);out['recorderNtp']=camera_ntp_status(name,ip,out);return self.reply(out)
            ep=endpoint(action);return self.reply({'settings':get(ip,ep),'properties':get(ip,ep+'/properties')})
        except Exception as e:self.reply({'error':str(e)},502)
    def do_POST(self):
        if not self.https_gate():return
        if setup_pending():return setup_page(self)
        if urllib.parse.urlsplit(self.path).path=='/login':return self.login()
        if not self.auth():return
        if isinstance(self.connection,ssl.SSLSocket) and session.BROWSER in session.cookies(self):
            try:webssh.origin(self,required=True)
            except webssh.Problem:return self.reply({'error':'Invalid origin'},403)
        if self.path.startswith('/api/whep/'):
            from eagle import state
            return whep.handle(self,{k:v for k,v in cams().items() if k not in state.policy()['paused']},webssh.origin,webssh.Problem)
        if self.path=='/logout':
            try:webssh.origin(self,required=True)
            except webssh.Problem:return self.reply({'error':'Invalid origin'},403)
            cap=session.host_token(self)
            if cap:
                try:linux_auth.call(self.user,cap,'revoke-vlan',{})
                except ValueError:pass
            session.revoke(self);webssh.invalidate(self.user)
            return self.browser_redirect('/login',token='')
        if self.path.startswith('/api/eagle/'):return eagle.dispatch(self,sys.modules[__name__])
        if self.headers.get('X-Camera-Panel')!='1' or self.headers.get('Content-Type')!='application/json':return self.reply({'error':'Invalid request'},403)
        try:
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=16384:raise ValueError('Invalid body')
            data=json.loads(self.rfile.read(n))
            if self.path.startswith('/api/webssh/'):
                return webssh.api(self,self.path,data,users,LOCK)
            if self.role=='viewer':return self.reply({'error':'Forbidden'},403)
            if self.role!='admin' and not re.fullmatch(r'/api/cam[0-9]+/(main|sub|ntp|sync|image|ptz)',self.path):return self.reply({'error':'Forbidden'},403)
            if self.path=='/api/updates/eagle':return eagle_releases.api(self,data,users)
            if self.path=='/api/updates':
                return updates.api(self,data,users)
            if self.path=='/api/security/fix':
                if not isinstance(self.connection,ssl.SSLSocket):return self.reply({'error':'HTTPS required'},403)
                if self.role!='admin':return self.reply({'error':'Forbidden'},403)
                if not valid_user(self.user,data.get('password','')):return self.reply({'error':'Administrator confirmation failed'},403)
                from security_center import remediate
                with LOCK:return self.reply(remediate(data.get('action','')))
            if self.path=='/api/users':
                with LOCK:
                    if self.web_identity != webssh.identity(self.user,users().get(self.user)):
                        return self.reply({'error':'Sign in again'},403)
                    if not valid_user(self.user,data.get('adminConfirm','')):
                        from eagle import diagnostics
                        diagnostics.log('accounts','authorization_failed',self.user,'warning')
                        raise ValueError('Enter the password of the administrator currently signed in, not the target user.')
                    from eagle import diagnostics
                    target=data.get('username')
                    if target in linux_auth.records() or (data.get('action')=='save' and target not in local_users()):
                        if not isinstance(self.connection,ssl.SSLSocket):raise ValueError('HTTPS required.')
                        if not users().get(self.user,{}).get('linux'):raise ValueError('Sign in with a Linux administrator to manage Linux users.')
                        linux_auth.call(self.user,data.get('adminConfirm'),'user',data)
                        session.revoke_user(target);webssh.invalidate(target)
                        diagnostics.log('accounts','user_'+data['action'],str(target)+' by '+self.user)
                        return self.reply(public_users())
                    result=update_user(self.user,data)
                    diagnostics.log('accounts','user_'+data['action'],str(target)+' by '+self.user)
                    if data.get('password') and data.get('username')==read('panel-auth.json',{}).get('username'):
                        set_panel(data['username'],data['password'])
                        (ROOT/'.web-password').unlink(missing_ok=True)
                    return self.reply(result)
            if self.path in ('/api/discover','/api/add','/api/discovered/network','/api/remove'):
                try:webssh.origin(self,required=True)
                except webssh.Problem:return self.reply({'error':'Open the panel over HTTPS from the same site.'},403)
                if self.web_identity!=webssh.identity(self.user,users().get(self.user)):
                    return self.reply({'error':'Sign in again'},403)
                if self.path=='/api/discover':return self.reply(discover_cameras())
                if self.path=='/api/remove':
                    with LOCK:return self.reply(remove_camera(data))
            with LOCK:
                if self.path=='/api/system/vlan':
                    if not isinstance(self.connection,ssl.SSLSocket) or not users().get(self.user,{}).get('linux'):raise ValueError('Sign in as a Linux administrator over HTTPS.')
                    webssh.origin(self,required=True)
                    cap=session.host_token(self)
                    if not cap:raise ValueError('Sign out and sign in as a Linux administrator after installing the host service.')
                    return self.reply(linux_auth.call(self.user,cap,'vlan',data))
                if self.path=='/api/system/roles':
                    global CAMNET
                    webssh.origin(self,required=True)
                    result=set_roles(data)
                    CAMNET=camera_net()
                    return self.reply(result)
                if self.path=='/api/system/dhcp-plan':
                    from system_network import dhcp_plan
                    plan=dhcp_plan(data,cams().values())
                    command='python3 eagle-host.py dhcp --device {device} --first {first} --last {last} --isolated --apply'.format(**data)
                    return self.reply(dict(plan=plan,command=command))
                if self.path=='/api/system/network':
                    if data.get('action')=='confirm':data={'action':'confirm','local_ip':self.connection.getsockname()[0]}
                    elif data.get('action') not in ('stage','rollback'):raise ValueError('Invalid operation')
                    return self.reply(system_helper(data))
                if self.path=='/api/discovered/network':return self.reply(configure_discovered(data))
                if self.path=='/api/add':return self.reply(add(data['ip'],data['username'],data['password'],data))
                if self.path=='/api/panel/auth':
                    if not valid_user(self.user,data['current']):raise ValueError('Wrong current password')
                    validate_credentials(data['username'],data['password'],True)
                    if data['password']==data['current']:raise ValueError('Choose a different password.')
                    db=local_users();new=data['username']
                    if self.user not in db or new=='root' or new in linux_auth.roles():raise ValueError('Manage Linux passwords on the host.')
                    if new!=self.user and new in db:raise ValueError('Username already exists')
                    d=db.pop(self.user)
                    if new!=self.user:d.pop('webssh_key',None)
                    salt=secrets.token_hex(16);d.update(salt=salt,hash=digest(data['password'],salt));db[new]=d;save('users.json',db)
                    webssh.invalidate(self.user);session.revoke_user(self.user)
                    if self.user==read('panel-auth.json',{}).get('username'):
                        set_panel(new,data['password'])
                        (ROOT/'.web-password').unlink(missing_ok=True)
                    return self.reply({'message':'Credentials changed; sign in again'})
                if self.path=='/api/system/ntp':
                    if self.role!='admin' or not isinstance(self.connection,ssl.SSLSocket):return self.reply({'error':'HTTPS administrator required'},403)
                    server=data.get('server','')
                    if not recorder_ntp.valid_upstream(server) or not recorder_ntp.probe(server)['ready']:raise ValueError('Upstream NTP server is invalid, unreachable or not synchronized.')
                    with LOCK:
                        out=linux_auth.call(self.user,data.get('adminConfirm',''),'ntp-upstream',{'server':server})
                        cfg=read('panel-settings.json',{});cfg['ntp_upstream']=server;save('panel-settings.json',cfg)
                    return self.reply(out)
                if self.path=='/api/panel/settings':
                    # Legacy UI field used to write all cameras. Keep this
                    # preference-only endpoint; never change existing cameras.
                    ntp=data.get('ntp','').strip()
                    if ntp and (len(ntp)>64 or not recorder_ntp.valid_upstream(ntp)):raise ValueError('Invalid NTP address')
                    cfg=read('panel-settings.json',{});cfg.pop('ap',None);cfg.pop('macs',None);cfg.update(ntp=ntp);save('panel-settings.json',cfg)
                    return self.reply({'message':'Preference saved; existing camera NTP settings unchanged. New cameras default to Eagle NVR.','cameras':{}})
                ptz=re.fullmatch('/api/(cam[0-9]+)/ptz',self.path)
                if ptz:
                    name=ptz.group(1);return self.reply(camera_ptz(name,cams()[name],data))
                osd=re.fullmatch('/api/(cam[0-9]+)/camera-osd',self.path)
                if osd:
                    name=osd.group(1);return self.reply(native_camera_osd(name,cams()[name],data))
                net=re.fullmatch('/api/(cam[0-9]+)/(network|reconnect)',self.path)
                if net:
                    name,action=net.groups()
                    if protocol(name)=='onvif':return self.reply(onvif_network(name,action,data))
                    sdk_only(name);return self.reply(apply_network(name,data) if action=='network' else reconnect_network(name,data))
                m=re.fullmatch('/api/(cam[0-9]+|all|selected)/(main|sub|ntp|sync|credentials|image)',self.path)
                if not m:return self.reply({'error':'Not found'},404)
                target,action=m.groups()
                if target=='selected':
                    target=data.pop('cameras',None)
                    selection(target)
                if action=='credentials':
                    u,p=data['username'],data['password'];validate_credentials(u,p)
                    def fn(name,ip):check_camera(ip,u,p);save_camera_auth(ip,u,p);bump(name);return 'Connection verified; gateway credentials saved'
                elif action=='image':fn=lambda name,ip:apply_image(ip,data)
                elif action=='ntp':fn=lambda name,ip:configure_recorder_ntp(name,ip,data['recorder']) if 'recorder' in data else apply_ntp(ip,data)
                elif action=='sync':
                    data['_received']=time.monotonic();fn=lambda name,ip:sync_browser(ip,data)
                else:fn=lambda name,ip:apply_video(name,ip,action,data)
                def dispatch(name,ip):
                    if protocol(name)=='onvif' and action not in ('main','sub'):
                        if action=='credentials':
                            import universal
                            u,p=data['username'],data['password']
                            validate_credentials(u,p)
                            client=registered_onvif(name,ip,(u,p))
                            client.info()
                            streams=universal.urls(ip,dict(username=u,password=p,**client.streams()))
                            info=universal.verify_streams(streams)
                            universal.store(name,streams,info)
                            return 'Verified. Saved for next stream connection.'
                        client=registered_onvif(name,ip)
                        if action=='image':return client.imaging(data)
                        if action=='ntp':
                            if 'recorder' in data:return configure_recorder_ntp(name,ip,data['recorder'])
                            if not recorder_ntp.valid_upstream(data.get('server')):raise ValueError('Enter a valid NTP server.')
                            result=client.clock_update(data['server']);clock_sync_mode(name,write=True);return result
                        if action=='sync':
                            result=client.clock_update();clock_sync_mode(name,write=True);return result
                    if action not in ('main','sub'):sdk_only(name)
                    result=fn(name,ip)
                    if action=='sync' or (action=='ntp' and 'recorder' not in data):clock_sync_mode(name,write=True)
                    return result
                return self.reply(batch(target,dispatch))
        except Exception as e:self.reply({'error':str(e)},400)
def maintain_recorder_clocks_once(now=None):
    now=time.time() if now is None else now
    cfg=read('panel-settings.json',{})
    modes=cfg.get('recorder_clock_sync',{});checked=cfg.get('recorder_clock_checked',{})
    if not isinstance(modes,dict):return
    if not isinstance(checked,dict):checked={}
    paused=set(eagle_state.policy().get('paused',[]))
    due=[(name,ip,modes[name]) for name,ip in cams().items()
         if modes.get(name) in ('native','managed','pending') and name not in paused and
         (protocol(name)=='netsdk' or (modes[name]=='pending' and protocol(name)=='onvif')) and
         clock_check_due(checked.get(name),now,CLOCK_PENDING_INTERVAL if modes[name]=='pending' else CLOCK_SYNC_INTERVAL)]
    if not due or not recorder_ntp.probe('127.0.0.1')['ready']:return
    for name,ip,mode in due:
        if not claim_clock_check(name,mode,now):continue
        try:
            # Serialize with explicit camera settings, so an operator's
            # custom NTP choice cannot race a pending/default write.
            with LOCK:
                if clock_sync_mode(name)!=mode:continue
                if mode=='pending':
                    configure_recorder_ntp(name,ip,True)
                    continue
                zone,offset=recorder_ntp.recorder_zone();current=get(ip,'/NetSDK/System/time')
                config=current.get('ntp',{})
                if mode=='native':
                    if not config.get('ntpEnabled') or config.get('ntpServerDomain')!=recorder_ntp.camera_address(ip):
                        # An external camera configuration changed; preserve it.
                        clock_sync_mode(name,write=True)
                    elif current.get('timeZone')!=zone:sdk_timezone(ip,zone)
                elif config.get('ntpEnabled'):
                    clock_sync_mode(name,write=True)  # custom NTP replaces managed mode
                else:
                    diff=abs(datetime.datetime.fromisoformat(current['localTime']).timestamp()-time.time())
                    if current.get('timeZone')!=zone or diff>3:
                        sync_browser(ip,{'timestamp':time.time()*1000,'offset':offset,'_received':time.monotonic()})
        except Exception as e:print('Camera clock maintenance:',name,type(e).__name__,flush=True)

def maintain_recorder_clocks():
    while True:
        time.sleep(300) # Cheap local due-date check; camera queries at most daily.
        try:maintain_recorder_clocks_once()
        except Exception as e:print('Recorder clock maintenance:',type(e).__name__,flush=True)

if __name__=='__main__':
    init_panel()
    threading.Thread(target=maintain_recorder_clocks,daemon=True,name='eagle-clock-sync').start()
    import ssl
    server=ThreadingHTTPServer((os.getenv('WEB_BIND','0.0.0.0'),int(os.getenv('WEB_PORT','8088'))),Handler)
    cert=ROOT/'tls/server.crt';key=ROOT/'tls/server.key'
    if cert.exists() and key.exists():
        secure=ThreadingHTTPServer((os.getenv('WEB_BIND','0.0.0.0'),int(os.getenv('WEB_HTTPS_PORT','8443'))),Handler)
        server.https_port=secure.server_port
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(str(cert),str(key));secure.socket=ctx.wrap_socket(secure.socket,server_side=True,do_handshake_on_connect=False)
        threading.Thread(target=secure.serve_forever,daemon=True).start()
    threading.Thread(target=eagle.periodic,args=(LOCK,),daemon=True).start()
    threading.Thread(target=eagle_releases.periodic,daemon=True).start()
    server.serve_forever()
