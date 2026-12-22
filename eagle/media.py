"""Private camera transport and independently switchable LAN distribution."""
import contextlib
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import base64
import yaml

import credentials as db
from . import state
from .signal_health import SignalGate
from .transport import WHEP_PORT,webrtc_enabled

PRIVATE=18554
PUBLIC=8554
API=19987
COMMON=dict(readTimeout='30s',writeTimeout='30s',moq=False,rtmp=False,hls=False,webrtc=False,srt=False,api=False,metrics=False,
            playback=False,pprof=False,rtspTransports=['tcp'],logLevel='warn')
LOCAL=['127.0.0.1/32']


def paths(names):
    return [n+'_'+s for n in names for s in ('main','sub')]


def private_config(names,policy,prefix=None,bridge=True,*,warm_main=(),native=None):
    cfg=dict(COMMON,rtspAddress='127.0.0.1:'+str(PRIVATE),paths={},authInternalUsers=[
        dict(user='any',ips=LOCAL,permissions=[dict(action='publish'),dict(action='read')])])
    main_on=set(policy['record']) | set(warm_main)
    sub_on=set(state.worker_channels(policy))
    for name in names:
        if name in policy.get('paused',[]):continue
        for mode in ('main','sub'):
            tag=name+'_'+mode
            item={}
            warm=name in (main_on if mode=='main' else sub_on)
            if bridge and tag in (native or {}):
                item.update(source=native[tag],rtspTransport='tcp',sourceOnDemand=not warm,
                            sourceOnDemandStartTimeout='35s',sourceOnDemandCloseAfter='15s')
            elif bridge and warm:
                item.update(runOnInit='python3 bridge.py',runOnInitRestart=True)
            elif bridge:
                # Don't repeatedly connect to an unarmed/unanalysed source with no viewers.
                item.update(runOnDemand='python3 bridge.py',runOnDemandRestart=False,
                            runOnDemandStartTimeout='35s',runOnDemandCloseAfter='15s')
            destination=prefix.get(name) if isinstance(prefix,dict) else prefix
            if destination and name in policy['record'] and mode=='main':
                days=policy['days']
                item.update(record=True,recordFormat='fmp4',recordPath=destination+'/%path/%Y%m%d/%s-%f',
                            recordPartDuration='1s',recordSegmentDuration=str(policy['segment'])+'s',
                            recordDeleteAfter=str(days*24)+'h' if days else '0s',
                            runOnRecordSegmentComplete='python3 -m eagle.archive_notice')
            cfg['paths'][tag]=item
    return cfg


def event_record_sources(policy):
    return {c for c in policy['record'] if c not in policy.get('paused',[]) and state.mode(policy,c) in ('ai','motion')}


def public_config(names,policy,token):
    original=yaml.safe_load((db.ROOT/'mediamtx.yml').read_text())
    if (original.get('authMethod','internal')!='internal' or
            original.get('rtspEncryption','no') not in ('no',False)):
        raise state.Error('Custom authentication or RTSPS requires a separate approved profile.')
    readers=[]
    for user in original.get('authInternalUsers',[]) or []:
        perms=[p for p in user.get('permissions',[]) if p.get('action')=='read']
        if perms:
            readers.append({k:v for k,v in user.items() if k in ('user','pass','ips')}|dict(permissions=perms))
    if not readers:
        raise state.Error('No RTSP read policy in mediamtx.yml. Configure permitted readers first.')
    readers.append(dict(user='eagle-control',**{'pass':token},ips=LOCAL,permissions=[dict(action='api')]))
    address=original.get('rtspAddress',':8554')
    if not isinstance(address,str) or not address.endswith(':8554'):
        raise state.Error('This release requires the existing RTSP listening port 8554.')
    roles=db.read('panel-settings.json',{}).get('interfaces',{})
    if roles:
        import ipaddress,socket,fcntl,struct
        address=str(ipaddress.IPv4Address(roles['outputIP']))+':8554'
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
            result=fcntl.ioctl(sock.fileno(),0x8915,struct.pack('256s',roles['output'].encode()[:15]))
            if socket.inet_ntoa(result[20:24])!=roles['outputIP']:raise state.Error('Check the primary RTSP interface address.')
    enabled=set(names)-set(policy['disabled'])-set(policy.get('paused',[]))
    feeds={tag:dict(source=f'rtsp://127.0.0.1:{PRIVATE}/'+tag,sourceOnDemand=True,rtspTransport='tcp')
           for tag in paths(sorted(enabled))}
    return dict(COMMON,rtspAddress=address,authInternalUsers=readers,paths=feeds,
                rtspAuthMethods=original.get('rtspAuthMethods',['basic']),
                api=True,apiAddress=f'127.0.0.1:{API}')


def observed(token,port=API):
    req=urllib.request.Request(f'http://127.0.0.1:{port}/v3/config/paths/list?itemsPerPage=1000')
    req.add_header('Authorization','Basic '+base64.b64encode(('eagle-control:'+token).encode()).decode())
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=.6) as resp:
        result=json.load(resp)
    return {e['name'] for e in result['items']}


def stop(p):
    if not p:return
    if p.poll() is None:
        p.send_signal(signal.SIGINT)
        try:p.wait(6)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):os.killpg(p.pid,signal.SIGKILL)
            p.wait()


class Server:
    def __init__(self,name):
        self.path=db.ROOT/('.eagle-'+name+'.yml')
        self.p=None
        self.last=None
        self.change=0
        self.retry=0

    def running(self):
        return self.p is not None and self.p.poll() is None

    def close(self):
        stop(self.p)
        self.p=self.last=None
        self.path.unlink(missing_ok=True)

    def sync(self,cfg):
        if not cfg:
            self.close()
            return
        if self.last!=cfg:
            state.atomic(self.path,yaml.safe_dump(cfg,sort_keys=False).encode())
            self.last=cfg
            self.change=time.monotonic()
        if not self.running() and time.monotonic()>=self.retry:
            self.retry=time.monotonic()+5
            env={k:v for k,v in os.environ.items() if not k.startswith('MTX_')}
            env['TZ']='UTC'
            self.p=subprocess.Popen([str(db.ROOT/'bin/mediamtx'),str(self.path)],cwd=db.ROOT,
                                     env=env,start_new_session=True,stdin=subprocess.DEVNULL)
            self.change=time.monotonic()


class Media:
    def __init__(self,bridge=True):
        self.bridge=bridge
        self.private=Server('ingest')
        self.public=Server('distribution')
        self.token=secrets.token_urlsafe(32)
        self.pinned={}
        self.current=None
        self.retired=[]
        self.observed=set()

    def fail_closed(self):
        self.public.close()

    def close(self):
        self.fail_closed()
        self.private.close()
        for fd,_ in self.pinned.values():os.close(fd)
        self.pinned.clear()
        for _,fd in self.retired:os.close(fd)
        self.retired.clear()

    def storage(self,policy):
        # Pin each disk independently so an unmounted disk cannot redirect to root.
        now=time.monotonic()
        for expires,fd in list(self.retired):
            if now>expires:
                os.close(fd)
                self.retired.remove((expires,fd))
        if not policy['record'] and not policy['detect']:
            wanted=[]
        else:
            wanted=state.available_pool(policy)
        if self.current not in wanted:
            old=self.current
            # Reuse current persisted volume after a restart where possible.
            preferred=db.read('eagle-status.json',{}).get('record_volume')
            self.current=preferred if preferred in wanted else (wanted[0] if wanted else None)
            if old!=self.current:
                from . import diagnostics
                diagnostics.log('storage','pool_switch',str(old or 'none')+' → '+str(self.current or 'none'))
        for name in set(self.pinned)-({self.current} if self.current else set()):
            fd,_=self.pinned.pop(name);self.retired.append((now+30,fd))
        prefixes={};errors={}
        if self.current and policy['record']:
            try:
                folder=state.directory(self.current,'video',create=True)
                st=folder.stat();key=(st.st_dev,st.st_ino)
                old=self.pinned.get(self.current)
                if old is None or old[1]!=key:
                    fd=os.open(folder,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                    if old:self.retired.append((now+30,old[0]))
                    self.pinned[self.current]=(fd,key)
                prefix=f'/proc/{os.getpid()}/fd/{self.pinned[self.current][0]}'
                prefixes={cam:prefix for cam in policy['record']}
            except (OSError,state.Error):
                errors[self.current]='offline, read-only or full'
        elif policy['record'] and not self.current:errors['pool']='No writable recording volume'
        return prefixes,errors

    def tick(self,names,policy,active=None):
        info={'problem':'','storage_error':'','published':[],'public':False}
        # Existing policy remains intact; only the active subset is recorded.
        paused=set(policy.get('paused',[]));names=[n for n in names if n not in paused]
        selected=[n for n in (policy['record'] if active is None else active) if n not in paused]
        live_policy={**policy,'record':selected,'detect':list(state.worker_channels(policy))}
        prefix,errors=self.storage(live_policy)
        if errors:info['storage_error']='; '.join(name+': '+error for name,error in sorted(errors.items()))
        self.private.sync(private_config(names,live_policy,prefix,self.bridge,warm_main=event_record_sources(policy)))
        info.update(ingest=self.private.running(),armed=sorted(prefix) if self.private.running() else [],recording_modes=policy['recording_modes'],record_volume=self.current)
        if not policy['rtsp']:
            self.public.close()
            self.public.retry=0
            return info
        try:
            cfg=public_config(names,policy,self.token)
            self.public.sync(cfg)
        except Exception as exc:
            self.public.close()
            info['problem']=str(exc) if isinstance(exc,state.Error) else 'Invalid RTSP configuration.'
            return info
        try:actual=observed(self.token) if self.public.running() else None
        except Exception:actual=None
        if actual!=set(cfg['paths']):
            info['problem']='Applying RTSP rules…'
            if time.monotonic()-self.public.change>4:
                self.public.close()
                self.public.retry=time.monotonic()+4
                info['problem']='RTSP stopped. Rules could not be verified. Check gateway.log.'
        else:
            info['public']=True
            info['published']=sorted(n for n in names if n+'_main' in actual and n+'_sub' in actual)
        return info


def unified_config(names,policy,token,prefix=None,bridge=True,*,address=':8554',api_port=API,warm_main=(),native=None):
    """Stable ingest paths; independently filter the external reader grants."""
    cfg=private_config(names,policy,prefix,bridge,warm_main=warm_main,native=native)
    inner={}
    for tag, settings in cfg['paths'].items():
        inner['ingest/'+tag]=settings
    cfg['paths']=inner
    cfg.update(rtspAddress=address,api=True,apiAddress=f'127.0.0.1:{api_port}')

    if webrtc_enabled():
        cfg.update(webrtc=True,webrtcAddress=f'127.0.0.1:{WHEP_PORT}',
                   webrtcLocalUDPAddress=':8189',webrtcAllowOrigins=[])
    cfg['authInternalUsers'].append(dict(user='eagle-control',**{'pass':token},ips=LOCAL,
                                         permissions=[dict(action='api')]))
    allowed=set()
    warning=''
    if not policy['rtsp']:
        return cfg,allowed,warning
    try:
        # Do not silently widen a deployment's selected listener interface.
        if db.read('panel-settings.json',{}).get('interfaces'):
            raise state.Error('Unified mode cannot publish with an interface-bound RTSP output.')
        external=public_config(names,policy,token)
        if external['rtspAddress']!=':8554':
            raise state.Error('Unified mode preserves only the default RTSP listen scope.')
        cfg['rtspAuthMethods']=external['rtspAuthMethods']
        for reader in external['authInternalUsers']:
            grants=[]
            for p in reader['permissions']:
                if p.get('action')!='read':
                    continue
                pattern=p.get('path') or ''
                matches={x for x in external['paths'] if not pattern or
                         (bool(re.search(pattern[1:],x)) if pattern.startswith('~') else x==pattern)}
                grants.extend(dict(action='read',path=x) for x in sorted(matches))
                allowed.update(matches)
            if grants:
                cfg['authInternalUsers'].append({**reader,'permissions':grants})
        port=address.rsplit(':',1)[-1]
        for name in sorted(allowed):
            inner[name]=dict(source=f'rtsp://127.0.0.1:{port}/ingest/{name}',
                             sourceOnDemand=True,rtspTransport='tcp')
    except (OSError,ValueError,TypeError,KeyError,AttributeError,re.error,yaml.YAMLError) as err:
        cfg['authInternalUsers']=cfg['authInternalUsers'][:2]
        allowed.clear()
        warning=str(err) if isinstance(err,state.Error) else 'Invalid RTSP distribution policy.'
    return cfg,allowed,warning


def native_observed(token):
    req=urllib.request.Request(f'http://127.0.0.1:{API}/v3/paths/list?itemsPerPage=1000')
    req.add_header('Authorization','Basic '+base64.b64encode(('eagle-control:'+token).encode()).decode())
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=.8) as resp:
        return {e['name']:e for e in json.load(resp)['items']}


class UnifiedMedia(Media):
    """One MediaMTX process; local ingest continues with LAN export disabled."""
    def __init__(self,bridge=True):
        super().__init__(bridge)
        self.private=Server('unified')
        self.safe_config=None
        self.native_state={};self.native_failed={};self.native_counters={};self.native_checked=0
        self.signal_gate=SignalGate();self.signal_bytes={}

    def fail_closed(self):
        if self.safe_config is not None:
            self.private.sync(self.safe_config)

    def close(self):
        self.safe_config=None
        super().close()

    def tick(self,names,policy,active=None):
        paused=set(policy.get('paused',[]));names=[n for n in names if n not in paused]
        selected=[n for n in (policy['record'] if active is None else active) if n not in paused]
        live={**policy,'record':selected,'detect':list(state.worker_channels(policy))}
        prefix,errors=self.storage(live)
        # If the administrator selected an explicit RTSP interface, do not
        # listen on additional interfaces in unified mode.
        original=yaml.safe_load((db.ROOT/'mediamtx.yml').read_text()) if (db.ROOT/'mediamtx.yml').exists() else {}
        default_listener=(isinstance(original,dict) and original.get('rtspAddress')==':8554' and
                          not db.read('panel-settings.json',{}).get('interfaces'))
        address=':8554' if default_listener else '127.0.0.1:8554'
        warm_main=event_record_sources(policy)
        import universal
        sources=universal.native_sources({n:ip for n,ip in state.cameras().items() if n in names},with_revision=True) if self.bridge else {}
        # Only a changed verified source or service restart clears a compatibility fallback.
        self.native_failed={k:v for k,v in self.native_failed.items() if sources.get(k)==v}
        direct={k:v[0] for k,v in sources.items() if k not in self.native_failed}
        cfg,allowed,warning=unified_config(names,live,self.token,prefix,self.bridge,address=address,warm_main=warm_main,native=direct)
        self.safe_config,_,_=unified_config(names,{**live,'rtsp':False},self.token,prefix,self.bridge,
                                            address=address,warm_main=warm_main,native=direct)
        self.private.sync(cfg)
        now=time.monotonic()
        if self.private.running() and now-self.native_checked>=2:
            self.native_checked=now
            try:
                actual_native=native_observed(self.token)
                expected={}
                next_bytes={}
                for tag,item in cfg['paths'].items():
                    if not tag.startswith('ingest/'):continue
                    cam,mode=tag.split('/')[1].rsplit('_',1)
                    row=actual_native.get(tag,{})
                    warm=bool(item.get('runOnInit')) or ('source' in item and not item.get('sourceOnDemand',False))
                    requested=bool(row.get('readers'))
                    if not warm and not requested:continue
                    receiving=bool(row.get('ready'))
                    received=row.get('bytesReceived')
                    if type(received)==int:
                        previous=self.signal_bytes.get(tag);next_bytes[tag]=received
                        if previous is not None and received==previous:receiving=False
                    expected.setdefault(cam,{})[mode]=receiving
                self.signal_bytes=next_bytes
                from . import diagnostics
                for cam,event,detail in self.signal_gate.update(expected,now):
                    diagnostics.log(cam,event,detail,'warning' if event=='signal_lost' else 'info')
                self.native_state={k:v for k,v in self.native_state.items() if k in direct}
                self.native_counters={k:v for k,v in self.native_counters.items() if k in direct}
                for tag,url in direct.items():
                    item=cfg['paths']['ingest/'+tag];row=actual_native.get('ingest/'+tag,{})
                    if row.get('ready'):
                        self.native_state.pop(tag,None)
                        received=row.get('bytesReceived')
                        if type(received)==int:
                            prev=self.native_counters.get(tag);self.native_counters[tag]=(now,received)
                            if prev and received>=prev[1] and now>prev[0]:
                                db.save(tag+'.metrics.json',dict(at=time.time(),kbps=round((received-prev[1])*8/(now-prev[0])/1000,1),fps=None,measurement='transport'))
                    elif not item.get('sourceOnDemand',False):
                        first=self.native_state.setdefault(tag,now)
                        if now-first>=45:
                            self.native_failed[tag]=sources[tag];self.native_state.pop(tag,None)
                            self.native_counters.pop(tag,None)
                            (db.ROOT/(tag+'.metrics.json')).unlink(missing_ok=True)
                            from . import diagnostics
                            diagnostics.log(tag,'native_rtsp_fallback','Native source did not become ready; using compatibility bridge','warning')
            except (OSError,KeyError,ValueError,TypeError):pass
        ready=False
        if self.private.running():
            try:
                ready=observed(self.token)==set(cfg['paths'])
            except (OSError,KeyError,ValueError):
                pass
        if not ready and not warning:
            warning='Waiting for unified media engine.'
        return dict(
            problem=warning,
            storage_error='; '.join(f'{name}: {error}' for name,error in sorted(errors.items())),
            ingest=ready,
            armed=sorted(prefix) if ready else [],
            recording_modes=policy['recording_modes'],
            record_volume=self.current,
            direct_ingest=sorted(k for k in direct if k not in self.native_failed),
            native_fallback=sorted(self.native_failed),
            signal_alerts={k:v for k,v in self.signal_gate.alarms().items() if k not in paused},
            paused=sorted(paused),
            public=ready and bool(allowed),
            published=sorted(n for n in names if n+'_main' in allowed and n+'_sub' in allowed) if ready else [],
        )
