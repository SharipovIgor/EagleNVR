"""Persistent NVR policy and pre-approved, marker-verified storage volumes."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import time

import credentials as db
from . import recording_schedule

CHANNEL = re.compile(r'cam[1-9][0-9]{0,5}')
VOLUME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}')
PROFILES = ('auto','cpu','coral-usb','coral-pci')
RECORD_MODES=('continuous','schedule','motion','ai')
CLASSES=('person','car','truck','bus','bicycle','motorcycle','pet','face','license_plate')
DEFAULT = dict(rtsp=True, disabled=[], volume='', record=[], detect=[], engine='auto',
               threshold=60, labels=['person','car','truck','pet','face','license_plate'], days=0, segment=60,
               recording_modes={},storage_pool=[],schedules={},event_hold=30,motion_sensitivity=50,overwrite=False,
               motion_masks={},motion_sensitivity_by_camera={},recognition_configured=False,paused=[])
RUNTIME_VARS=('WEB_BIND','WEB_PORT','WEB_HTTPS_PORT','WEB_ALLOWED_NET','CAMERA_NET',
              'CAMERA_DISCOVERY_NETS','EAGLE_MEDIA_MODE','EAGLE_WEBRTC','WEBSSH_HOST','WEBSSH_USER','WEBSSH_PORT',
              'WEBSSH_HOST_KEY_FILE','WEBSSH_ENABLED')


class Error(ValueError):
    pass


def load_env():
    for name,value in db.read('eagle-env.json',{}).items():
        if name in RUNTIME_VARS and isinstance(value,str):os.environ.setdefault(name,value)


def atomic(path,content):
    path=Path(path)
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
        d=os.open(path.parent,os.O_DIRECTORY)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def cameras():
    return {n:ip for n,ip in db.read('cameras.json',{'cameras':{}})['cameras'].items() if CHANNEL.fullmatch(n)}


def policy():
    stored=db.read('eagle.json',{})
    # Ignore the experimental per-camera destination field; it was never required.
    stored.pop('camera_volumes',None)
    if isinstance(stored.get("labels"),list):
        stored["labels"]=list(dict.fromkeys("pet" if x in ("cat","dog","bird","horse","sheep","cow") else x for x in stored["labels"]))
    if 'labels' in stored and not stored.get('recognition_configured') and isinstance(stored['labels'],list):
        stored['labels']=list(dict.fromkeys([*stored['labels'],'face','license_plate']))
    return {**DEFAULT,**stored}


def pool(c):
    return c['storage_pool'] or ([c['volume']] if c['volume'] else [])


def available_pool(c):
    res=[]
    for name in pool(c):
        try:volume(name,True);res.append(name)
        except (OSError,Error):continue
    return res


def event_volume(c):
    available=available_pool(c)
    current=db.read('eagle-status.json',{}).get('record_volume')
    if current in available:return current
    if available:return available[0]
    raise Error('No recording storage is available.')



def motion_sensitivity_for(c,cam):
    return c.get('motion_sensitivity_by_camera',{}).get(cam,c['motion_sensitivity'])


def mode(c,cam):
    return c['recording_modes'].get(cam,'continuous')


def scheduled(c,cam,now=None):
    # Legacy hourly and quarter-hour schedules preserve recorder-local time.
    grid=c['schedules'].get(cam,['1'*24]*7)
    return recording_schedule.scheduled(grid,now)


def worker_channels(c):
    return sorted((set(c['detect'])|{cam for cam in c['record'] if mode(c,cam) in ('ai','motion')})-set(c['paused']))


def active_channels(c,signals=None,now=None):
    now=time.time() if now is None else now
    signals=signals or {}
    fresh=0<=now-signals.get('at',0)<10
    out=[]
    for cam in c['record']:
        if cam in c['paused']:continue
        m=mode(c,cam)
        if m=='continuous' or (m=='schedule' and scheduled(c,cam,now)):
            out.append(cam)
        elif m in ('ai','motion') and fresh:
            at=signals.get('triggers',{}).get(cam,{}).get(m,0)
            if 0<=now-at<=c['event_hold']:out.append(cam)
    return out


def validate(c,channels):
    if set(c)!=set(DEFAULT) or type(c['rtsp'])!=bool or c['engine'] not in PROFILES:
        raise Error('Invalid recorder configuration.')
    if not isinstance(c['volume'],str) or c['volume'] and not VOLUME.fullmatch(c['volume']):
        raise Error('Invalid volume name.')
    if type(c['segment'])!=int or c['segment'] not in (60,300,600):raise Error('Select a 1, 5 or 10 minute recording segment.')
    if type(c['days'])!=int or not 0<=c['days']<=365 or type(c['threshold'])!=int or not 25<=c['threshold']<=99:
        raise Error('Check retention and AI confidence.')
    for key in ('disabled','paused','record','detect','labels'):
        values=c[key]
        if (not isinstance(values,list) or any(not isinstance(n,str) for n in values)
                or len(values)!=len(set(values)) or not set(values)<=set(CLASSES if key=='labels' else channels)):
            raise Error('Invalid channel or object class.')
    for field in ('recording_modes','schedules','motion_masks','motion_sensitivity_by_camera'):
        d=c[field]
        if not isinstance(d,dict) or not set(d)<=set(channels):raise Error('Invalid channel settings.')
    if type(c['recognition_configured'])!=bool:raise Error('Invalid recognition settings.')
    for rectangles in c['motion_masks'].values():
        if not isinstance(rectangles,list) or len(rectangles)>8:raise Error('Use at most eight motion masks per camera.')
        for box in rectangles:
            if (not isinstance(box,list) or len(box)!=4 or any(type(x)!=int or not 0<=x<=100 for x in box)
                    or box[0]>=box[2] or box[1]>=box[3]):
                raise Error('Motion masks must be rectangles in 0–100 percent coordinates.')
    if any(v not in RECORD_MODES for v in c['recording_modes'].values()):raise Error('Choose a recording mode.')
    volumes=c['storage_pool']
    if not isinstance(volumes,list) or any(not isinstance(v,str) or not VOLUME.fullmatch(v) for v in volumes) or len(set(volumes))!=len(volumes):raise Error('Choose valid recording pool disks.')
    try:
        for grid in c['schedules'].values():recording_schedule.validate_grid(grid)
    except ValueError as exc:raise Error('Invalid weekly schedule.') from exc
    if type(c['overwrite'])!=bool:raise Error('Invalid overwrite mode.')
    if type(c['event_hold'])!=int or not 10<=c['event_hold']<=300:raise Error('Set event hold between 10 and 300 seconds.')
    if type(c['motion_sensitivity'])!=int or not 1<=c['motion_sensitivity']<=100:raise Error('Set motion sensitivity between 1 and 100.')
    if any(type(v)!=int or not 1<=v<=100 for v in c['motion_sensitivity_by_camera'].values()):raise Error('Set individual motion sensitivity between 1 and 100.')
    if (c['detect'] or any(mode(c,cam)=='ai' for cam in c['record'])) and not c['labels']:raise Error('Select one or more object classes.')
    if (c['record'] or c['detect']) and not pool(c):raise Error('Select one or more recording pool disks.')


def register(name,folder):
    if not VOLUME.fullmatch(name):raise Error('Use letters, digits and dashes for the volume ID.')
    path=Path(folder).resolve(strict=True)
    if not path.is_dir() or path==Path('/') or path==db.ROOT or not os.access(path,os.W_OK):
        raise Error('Choose an existing, writable data directory.')
    marker=path/'.eagle-volume'
    if not marker.exists():
        with os.fdopen(os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as out:
            out.write(secrets.token_hex(16))
    if marker.is_symlink():raise Error('Invalid marker.')
    uid=marker.read_text().strip()
    if not re.fullmatch('[a-f0-9]{32}',uid):raise Error('Invalid volume marker.')
    cfg=db.read('volumes.json',{})
    if name in cfg and cfg[name]['id']!=uid:
        raise Error('This ID already belongs to another disk. Use a new ID.')
    cfg[name]=dict(path=str(path),id=uid)
    db.save('volumes.json',cfg)
    return str(path)


def unregister(name):
    cfg=db.read('volumes.json',{})
    if name not in cfg:raise Error('Unknown storage volume.')
    if db.read('eagle-data-store.json',{}).get('volume')==name:raise Error('Move the SQLite state store to another local volume before unregistering this disk.')
    active=policy()
    if name in pool(active) and (active['record'] or active['detect']):raise Error('Remove this disk from the recording pool and save before unregistering it.')
    if db.read('eagle-schedule.json',{}).get('volume')==name:raise Error('Disable or change the scheduled backup first.')
    remaining=[v for v in pool(active) if v!=name]
    active['storage_pool']=remaining
    active['volume']=remaining[0] if remaining else ''
    db.save('eagle.json',active)
    del cfg[name]
    db.save('volumes.json',cfg)
    return dict(ok=True)


def volume(name,write=False):
    item=db.read('volumes.json',{}).get(name)
    if not item:raise Error('Storage has not been registered.')
    path=Path(item['path'])
    marker=path/'.eagle-volume'
    if (not path.is_absolute() or path.resolve()!=path or marker.is_symlink() or
        not marker.is_file() or marker.read_text().strip()!=item['id']):
        raise Error('Storage offline or volume identity changed.')
    if write and (not os.access(path,os.W_OK) or shutil.disk_usage(path).free<256*1024*1024):
        raise Error('Storage is read-only or below the 256 MiB reserve.')
    return path


def directory(name,*parts,create=False):
    folder=volume(name,write=create)
    for part in ('EagleAI',*parts):
        if not re.fullmatch(r'[A-Za-z0-9_-]+',part):raise Error('Invalid storage location.')
        folder=folder/part
        if folder.is_symlink():raise Error('Invalid data directory.')
        if create:folder.mkdir(mode=0o700,exist_ok=True)
    return folder


def volumes():
    from . import storage_health
    result=[]
    try:mounts=storage_health.parse_mountinfo(Path('/proc/self/mountinfo').read_text())
    except OSError:mounts=[]
    for name,item in db.read('volumes.json',{}).items():
        row=dict(name=name,path=item['path'],available=False,kind='unknown',filesystem='')
        try:
            path=volume(name)
            usage=shutil.disk_usage(path)
            row.update(total=usage.total,free=usage.free,available=True,writable=os.access(path,os.W_OK))
            dev=path.stat().st_dev
            mount=storage_health.select_mount(path,mounts,dev=f'{os.major(dev)}:{os.minor(dev)}')
            if mount:row.update(filesystem=mount['filesystem'],kind=storage_health.storage_kind(mount['filesystem']))
        except (OSError,Error):pass
        result.append(row)
    return result


def change(data):
    c=policy()
    if data.get('action')=='rtsp':
        if type(data.get('enabled'))!=bool:raise Error('Choose on or off.')
        name=data.get('camera')
        if name is None:c['rtsp']=data['enabled']
        elif name in cameras():
            blocked=set(c['disabled'])
            if data['enabled']:blocked.discard(name)
            else:blocked.add(name)
            c['disabled']=sorted(blocked)
        else:raise Error('Unknown channel.')
    elif data.get('action')=='camera-active':
        name=data.get('camera');enabled=data.get('enabled')
        if name not in cameras() or type(enabled)!=bool:raise Error('Choose a registered camera and active state.')
        paused=set(c['paused'])
        if enabled:paused.discard(name)
        else:paused.add(name)
        c['paused']=sorted(paused)
    elif data.get('action')=='recording':
        for k in ('record','detect','volume','days','threshold','engine','labels','segment','recording_modes','storage_pool','schedules','event_hold','motion_sensitivity','overwrite','motion_masks','motion_sensitivity_by_camera'):
            if k in data:c[k]=data[k]
        if 'labels' in data:c['recognition_configured']=True
        if 'storage_pool' in data:
            if not isinstance(c['storage_pool'],list):raise Error('Invalid pool.')
            c['volume']=c['storage_pool'][0] if c['storage_pool'] else ''
        elif 'volume' in data and 'storage_pool' not in data:
            c['storage_pool']=[c['volume']] if c['volume'] else []
        validate(c,cameras())
        if not set(pool(c))<=set(db.read('volumes.json',{})):raise Error('Choose registered pool disks.')
        if (c['record'] or c['detect']) and not available_pool(c):raise Error('No writable recording pool disk is available.')
    else:raise Error('Unsupported recorder operation.')
    validate(c,cameras())
    db.save('eagle.json',c)
    return c


def status():
    data=db.read('eagle-status.json',{})
    if not 0<=time.time()-data.get('at',0)<12:return dict(online=False,public=False,ai='Offline')
    return {**data,'online':True}
