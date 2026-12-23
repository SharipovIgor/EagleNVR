"""HTTPS endpoints shared by the desktop console and installed mobile web app."""
import base64
from collections import OrderedDict
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import stat
import subprocess
import tempfile
import threading
import time
import urllib.parse

import credentials as db
import webssh
import math
from . import backup, state, nas, diagnostics, model_catalog, semantic, identities, deferred, trajectory, playback_cache, alarm_rules, storage_health, sftp_service, storage_monitor, alerts, regional

ROOT=Path(__file__).parent
PUBLIC={'/eagle.svg':'image/svg+xml','/manifest.webmanifest':'application/manifest+json',
        '/sw.js':'text/javascript; charset=utf-8'}
ASSETS={'/eagle/i18n.js':'text/javascript; charset=utf-8','/eagle/regional.js':'text/javascript; charset=utf-8','/eagle/table-menus.js':'text/javascript; charset=utf-8','/eagle/theme.js':'text/javascript; charset=utf-8','/eagle/themes.css':'text/css; charset=utf-8','/eagle/workspaces.js':'text/javascript; charset=utf-8','/eagle/display.js':'text/javascript; charset=utf-8','/eagle/workspaces.css':'text/css; charset=utf-8','/eagle/app.js':'text/javascript; charset=utf-8','/eagle/app.css':'text/css; charset=utf-8'}
CLIP=re.compile(r'([0-9]{10})-([0-9]{6})\.mp4')
ADMIN={'storage','rtsp','backup'}
FAIL={}
GUARD=threading.Lock()


def static(h,assets):
    path=urllib.parse.urlsplit(h.path).path
    if path not in assets:return False
    h.send_data(200,(ROOT/path.split('/')[-1]).read_bytes(),assets[path])
    return True


def day(epoch):
    return time.strftime('%Y%m%d',time.gmtime(epoch))


def recording_folders(volume, camera, stamp):
    # Unified ingest uses a namespaced MediaMTX path. Keep old recordings readable.
    for prefix in (('video','ingest'),('video',)):
        try:
            folder=state.directory(volume,*prefix,camera+'_main',stamp)
        except state.Error:
            if prefix==('video',):raise
            continue
        if folder.is_dir():yield folder


def recording_file(volume,camera,stamp,name):
    for folder in recording_folders(volume,camera,stamp):
        p=folder/name
        if not p.is_symlink() and p.is_file():return p
    raise state.Error('Recording unavailable.')


def event_box(value):
    if not isinstance(value,(tuple,list)) or len(value)!=4:return None
    if not all(type(x) in (int,float) and 0<=x<=1 for x in value):return None
    if value[2]<=value[0] or value[3]<=value[1]:return None
    return value


def event_value(row,volume,index):
    plates,links,crops,profiles=index
    label=row['label']
    description=str(row.get('description') or (row.get('species','') if label=='pet' else ''))[:2000]
    obj=dict(at=float(row['at']),label=label,score=int(row['score']),volume=volume,description=description)
    for key in ('event_id','parent_event_id'):
        if identities.valid_id(row.get(key)):obj[key]=row[key]
    box=event_box(row.get('box'))
    if box:obj['box']=box
    for key in ('sample_at','portrait_quality'):
        if type(row.get(key)) in (int,float) and math.isfinite(row[key]):obj[key]=row[key]
    eid=row.get('recognition_id')
    if not identities.valid_id(eid):eid=''
    if label=='face':
        if row.get('review_only') is True:obj['review_only']=True
        name=links.get(eid) or (crops[eid][1] if eid in crops else '') or str(row.get('face_name') or '')[:64]
        obj.update(display_name=name,detail=profiles.get(name,('',False))[0],can_name=bool(not name and eid in crops and crops[eid][0]))
        if profiles.get(name,('',False))[1]:obj['portrait_profile']=name
    if label=='license_plate':
        plate=identities.clean_plate(row.get('plate') or description)
        if plate:
            name,note=plates.get(plate,('',''))
            obj.update(plate=plate,display_name=name,detail=note,can_name=True)
    if eid:
        obj['recognition_id']=eid
        obj['image_available']=eid in crops
    return obj


def correlate_events(rows):
    import bisect
    linked={e['parent_event_id']:e for e in rows if 'parent_event_id' in e}
    keys=('label','display_name','description','detail','plate','recognition_id','image_available','portrait_profile','can_name','sample_at','portrait_quality','parent_event_id','review_only')
    direct={kind:sorted([e for e in rows if e['label']==kind and 'box' in e and 'parent_event_id' not in e],
                        key=lambda e:e['at']) for kind in ('face','license_plate')}
    stamps={kind:[e['at'] for e in items] for kind,items in direct.items()}
    for e in rows:
        e.pop('nearby',None)
        exact=linked.get(e.get('event_id'))
        if exact:
            e['nearby']={k:v for k,v in exact.items() if k in keys}
            continue
        if 'box' not in e:continue
        kind='face' if e['label']=='person' else 'license_plate' if e['label'] in ('car','truck','bus','motorcycle') else ''
        if not kind:continue
        y,x,Y,X=e['box'];t=e['at'];candidates=[]
        for other in direct[kind][bisect.bisect_left(stamps[kind],t-5):bisect.bisect_right(stamps[kind],t+5)]:
            a,b,c,d=other['box']
            if y<=(a+c)/2<=Y and x<=(b+d)/2<=X and (c-a)*(d-b)<.60*(Y-y)*(X-x):
                candidates.append(other)
                if len(candidates)>1:break
        if len(candidates)==1:
            e['nearby']={k:v for k,v in candidates[0].items() if k in keys}


def base_event_id(row,camera,volume):
    """Current IDs and a stable, scoped ID for older immutable JSONL rows."""
    if identities.valid_id(row.get('event_id')):return row['event_id']
    canonical=json.dumps(row,sort_keys=True,separators=(',',':'),ensure_ascii=True)
    return hashlib.sha256((camera+'\\0'+volume+'\\0'+canonical).encode()).hexdigest()[:32]


def event_time_matches(a,b):
    # JSONL stores milliseconds; the corresponding job retains the precise timestamp.
    return type(a) in (int,float) and type(b) in (int,float) and math.isfinite(a) and math.isfinite(b) and abs(a-b)<=.005


def stored_base_event(camera,volume,ident,at):
    for stamp in {day(at),day(max(0,at-.005))}:
        path=state.directory(volume,'events',camera)/(stamp+'.jsonl')
        try:fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError:continue
        with os.fdopen(fd,'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):raise state.Error('Invalid AI event log.')
            for line in f:
                try:
                    row=json.loads(line)
                    if (row.get('camera',camera)==camera and
                        row.get('label') in (*state.CLASSES,'motion','semantic') and
                        event_time_matches(row.get('at'),at) and base_event_id(row,camera,volume)==ident):
                        return row
                except (ValueError,TypeError,AttributeError):continue
    return None


def delete_event(data):
    camera,volume,ident,kind,at=(data.get(k) for k in ('camera','volume','id','kind','at'))
    if (not isinstance(camera,str) or camera not in state.cameras() or
        not isinstance(volume,str) or not state.VOLUME.fullmatch(volume) or
        not identities.valid_id(ident) or kind not in ('base','enrichment') or
        type(at) not in (int,float) or not math.isfinite(at) or not 0<at<5000000000):
        raise state.Error('Choose a valid AI event.')
    state.volume(volume)
    deleted=dict(camera=camera,volume=volume,id=ident,kind=kind)
    # Scan the immutable log before taking SQLite's write lock. Recheck any existing
    # tombstone inside the transaction; absence of a raw log after normal retention
    # is still idempotent for a previously verified deletion.
    try:raw=stored_base_event(camera,volume,ident,at) if kind=='base' else None
    except OSError:raw=None
    with identities.index() as c:
        c.execute('begin immediate')
        prior=identities.deleted_at(c,camera,volume,ident,kind)
        if prior is not None:
            if not event_time_matches(prior,at):raise state.Error('AI event timestamp does not match.')
            return dict(ok=True,deleted=deleted)
        job=c.execute("select captured from enrichment_jobs where id=? and camera=? and volume=?",(ident,camera,volume)).fetchone()
        result=c.execute("select captured,data from enrichment_results where job_id=? and camera=? and volume=?",(ident,camera,volume)).fetchone()
        if kind=='base':
            if raw is None:raise state.Error('AI event was not found in the selected channel and volume.')
            captured=float(raw['at'])
        else:
            base_deleted=identities.deleted_at(c,camera,volume,ident,'base')
            candidates=[r[0] for r in (job,result) if r is not None]
            if base_deleted is not None:candidates.append(base_deleted)
            if not candidates or not all(event_time_matches(v,at) for v in candidates):
                raise state.Error('Recognition event was not found in the selected channel and volume.')
            captured=float(candidates[0])
        if any(r is not None and not event_time_matches(r[0],captured) for r in (job,result)):
            raise state.Error('AI event timestamp does not match its recognition record.')
        c.execute("insert into event_tombstones values(?,?,?,?,?,?)",(camera,volume,ident,kind,captured,time.time()))
        # The raw log is append-only and never rewritten here. Only derived samples,
        # their event links, and recognition results are removed. Profiles, enrolled
        # gallery vectors, plate aliases and original video are intentionally untouched.
        crop_ids=set()
        if raw and raw.get('label') in ('face','license_plate') and identities.valid_id(raw.get('recognition_id')):
            crop_ids.add(raw['recognition_id'])
        if result:
            payload=json.loads(result[1])
            eid=payload.get('recognition_id')
            if identities.valid_id(eid):crop_ids.add(eid)
            c.execute("delete from enrichment_results where job_id=? and camera=? and volume=?",(ident,camera,volume))
        for eid in crop_ids:
            c.execute("delete from face_links where id=?",(eid,))
            c.execute("delete from crops where id=?",(eid,))
        if job:
            c.execute("update enrichment_jobs set status='dismissed' where id=? and camera=? and volume=?",(ident,camera,volume))
            c.execute("delete from enrichment_reanalysis where job_id=?",(ident,))
    if kind=='base':
        # The immutable event log and recording remain; the lightweight track
        # sidecar is removed and marked so a still-active worker cannot recreate it.
        try:trajectory.remove(camera,volume,ident,captured)
        except (OSError,state.Error):pass
    return dict(ok=True,deleted=deleted)


def playback(query):
    camera=query['camera']
    if camera not in state.cameras():raise state.Error('Choose a registered channel.')
    volume=query['volume']
    begin,end=int(query['begin']),int(query['end'])
    if not 0<begin<end<5000000000 or end-begin>90000:raise state.Error('Select one day.')
    if volume=='*':
        clips=[];events=[];offline=[];deleted=[]
        for disk in db.read('volumes.json',{}):
            try:
                result=playback({**query,'volume':disk});clips.extend(result['clips']);events.extend(result['events']);deleted.extend(result['deleted'])
            except (OSError,state.Error):offline.append(disk)
        correlate_events(events)
        return dict(clips=sorted(clips,key=lambda c:c['at']),events=sorted(events,key=lambda e:e['at'])[-10000:],offline=offline,deleted=deleted)
    clips=[];events=[];seen=set()
    try: identity_index=identities.public_index()
    except (OSError,state.Error,identities.sqlite3.Error):identity_index=({}, {}, {}, {})
    for stamp in sorted({day(begin-900),day(begin),day(end-1),day((begin+end)/2)}):
        for folder in recording_folders(volume,camera,stamp):
            for entry in folder.iterdir():
                match=CLIP.fullmatch(entry.name)
                if not match or entry.is_symlink() or entry.name in seen:continue
                start=int(match[1])+int(match[2])/1e6
                if not begin-900<start<end:continue
                try:st=entry.stat()
                except OSError:continue
                if st.st_size<1024 or not stat.S_ISREG(st.st_mode) or time.time()-st.st_mtime<3:continue
                seen.add(entry.name)
                clips.append(dict(at=start,file=entry.name,size=st.st_size,end=max(start+1,st.st_mtime),volume=volume))
        log=state.directory(volume,'events',camera)/(stamp+'.jsonl')
        if log.is_file() and not log.is_symlink():
            with log.open('rb') as f:
                for line in f:
                    try:
                        e=json.loads(line)
                        if begin<=e['at']<end and e['label'] in (*state.CLASSES,'motion','semantic'):
                            events.append(event_value({**e,'event_id':base_event_id(e,camera,volume)},volume,identity_index))
                    except (KeyError,TypeError,ValueError):continue
    try:
        enriched,status=deferred.events(camera,volume,begin,end)
        for row in events:
            if row.get('event_id') in status:row['recognition_status']=status[row['event_id']]
        events.extend(event_value(row,volume,identity_index) for row in enriched)
    except (OSError,state.Error,identities.sqlite3.Error):
        pass  # Base recording/events stay visible if the local enrichment DB is unavailable.
    # Fail closed if the tombstone index is inaccessible: returning immutable rows
    # without their deletion metadata would resurrect a previously dismissed event.
    try:deleted=identities.deleted_events(camera,volume,begin,end)
    except (OSError,state.Error,identities.sqlite3.Error):
        clips.sort(key=lambda x:x['at'])
        for i,c in enumerate(clips):
            if i+1<len(clips):c['end']=min(c['end'],clips[i+1]['at'])
        return dict(clips=[c for c in clips if c['end']>=begin],events=[],deleted=[],offline=[volume])
    base_deleted={r['id'] for r in deleted if r['kind']=='base'}
    enrichment_deleted={r['id'] for r in deleted if r['kind']=='enrichment'}
    events=[e for e in events if e.get('event_id') not in base_deleted and
            e.get('parent_event_id') not in base_deleted and e.get('parent_event_id') not in enrichment_deleted]
    events.sort(key=lambda x:x['at'])
    clips.sort(key=lambda x:x['at'])
    for i,c in enumerate(clips):
        if i+1<len(clips):c['end']=min(c['end'],clips[i+1]['at'])
    correlate_events(events)
    return dict(clips=[c for c in clips if c['end']>=begin],events=events[-10000:],deleted=deleted)


_playback_lock=threading.Lock()
_audio_checked=OrderedDict()
_playback_cache=playback_cache.Cache()
def browser_clip(f,st, *, video_only=False):
    # Source and download remain immutable; incompatible audio goes only to RAM.
    fd=f.fileno()
    source='/proc/self/fd/'+str(fd)
    key=hashlib.sha256(str((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)).encode()).hexdigest()
    if video_only:key=hashlib.sha256((key+":video-only").encode()).hexdigest()
    converted=_playback_cache.get(key)
    if converted:return converted
    if video_only:
        try:return _playback_cache.remux(key,f,st,video_only=True)
        except playback_cache.Error as exc:raise state.Error(str(exc)) from exc
    with _playback_lock:
        if key in _audio_checked:
            compatible=_audio_checked[key]
            _audio_checked.move_to_end(key)
        else:
            probe=subprocess.run(['ffprobe','-v','error','-select_streams','a:0','-show_entries','stream=codec_name','-of','default=nw=1:nk=1',source],pass_fds=(fd,),capture_output=True,timeout=10)
            if probe.returncode:return None
            compatible=probe.stdout.strip() in (b'',b'aac')
            _audio_checked[key]=compatible
            if len(_audio_checked)>256:_audio_checked.popitem(last=False)
    if compatible:return None
    try:return _playback_cache.remux(key,f,st)
    except playback_cache.Error as exc:raise state.Error(str(exc)) from exc

_frame_probe_lock=threading.Lock()
def frame_positions(q):
    # Only explicit frame-step requests inspect the exact representation being played.
    tag,name=q['camera'],q['file'];m=CLIP.fullmatch(name)
    if not m or tag not in state.cameras():raise state.Error('Invalid recording.')
    source=recording_file(q['volume'],tag,day(int(m[1])),name)
    if not _frame_probe_lock.acquire(blocking=False):raise state.Error('Frame index busy; try again.')
    try:
        with os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f,contextlib.ExitStack() as stack:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or not st.st_size:raise state.Error('Recording unavailable.')
            converted=browser_clip(f,st,video_only=q.get('sound')=='off')
            if converted:f=stack.enter_context(converted)
            fd=f.fileno()
            try:
                r=subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-read_intervals','%+#20001','-show_entries','packet=pts_time','-of','csv=p=0','/proc/self/fd/'+str(fd)],pass_fds=(fd,),capture_output=True,text=True,timeout=8,check=True)
                pts=sorted({float(line.split(',')[0]) for line in r.stdout.splitlines() if line.strip() and line.split(',')[0]!='N/A'})
                if not pts or len(pts)>20000 or any(not math.isfinite(t) or t<0 for t in pts):raise ValueError()
            except (OSError,subprocess.SubprocessError,ValueError):raise state.Error('Frame index unavailable.')
            return {'positions':pts}
    finally:_frame_probe_lock.release()

def send_clip(h,q):
    tag=q['camera'];name=q['file']
    m=CLIP.fullmatch(name)
    if not m or tag not in state.cameras():raise state.Error('Invalid recording.')
    source=recording_file(q['volume'],tag,day(int(m[1])),name)
    with os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or not st.st_size:raise state.Error('Recording unavailable.')
        with contextlib.ExitStack() as stack:
            converted=browser_clip(f,st,video_only=q.get('sound')=='off') if q.get('download')!='1' else None
            if converted:f=stack.enter_context(converted)
            return send_clip_bytes(h,q,tag,name,f)
def send_clip_bytes(h,q,tag,name,f):
        size=os.fstat(f.fileno()).st_size
        first,last=0,size-1
        value=h.headers.get('Range')
        if value:
            r=re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})',value)
            if r and r[1]:
                first=int(r[1])
                if r[2]:last=min(last,int(r[2]))
            elif r and r[2]:first=max(0,size-int(r[2]))
            else:first=size
            if first>last:
                h.send_response(416);h.send_header('Content-Range',f'bytes */{size}')
                h.send_header('Content-Length','0');h.end_headers();return
        h.send_response(206 if value else 200)
        h.send_header('Accept-Ranges','bytes')
        h.send_header('Content-Type','video/mp4')
        if q.get('download')=='1':h.send_header('Content-Disposition',f'attachment; filename="{tag}-{name}"')
        h.send_header('Cache-Control','no-store')
        if value:h.send_header('Content-Range',f'bytes {first}-{last}/{size}')
        remaining=last-first+1
        h.send_header('Content-Length',str(remaining));h.end_headers()
        f.seek(first)
        with contextlib.suppress(OSError):
            while remaining:
                chunk=f.read(min(256*1024,remaining))
                if not chunk:break
                h.wfile.write(chunk)
                remaining-=len(chunk)


def confirm(h,data,web):
    addr=h.client_address[0]
    with GUARD:
        now=time.monotonic()
        recent=[t for t in FAIL.get(addr,[]) if now-t<90]
        if len(recent)>=5:raise state.Error('Try again after 90 seconds.')
        if not web.valid_user(h.user,data.get('admin','')):
            FAIL[addr]=recent+[now]
            raise state.Error('Incorrect VMS administrator password.')
        FAIL.pop(addr,None)


def archive(h,data,web):
    if not backup.GATE.acquire(False):raise state.Error('Another backup operation is running.')
    try:
        confirm(h,data,web)
        action=data.get('action')
        phrase=data.get('phrase','')
        if action=='export':
            result=backup.pack(phrase)
            return h.send_data(200,result,'application/octet-stream')
        if action=='schedule':
            status=backup.configure(data['volume'],data['hours'],phrase)
            if not status.get('ok'):raise state.Error('Backup failed. Check the storage and keys.')
            return h.reply(backup.schedule())
        if action=='stop':
            (db.ROOT/'eagle-schedule.json').unlink(missing_ok=True)
            return h.reply(backup.schedule())
        if action not in ('inspect','restore'):raise state.Error('Unsupported backup operation.')
        files,meta=backup.unpack(base64.b64decode(data['blob'],validate=True),phrase)
        if action=='inspect':return h.reply(meta)
        if not data.get('confirmed') or data.get('digest')!=meta['digest']:
            raise state.Error('Review the selected backup before restoring.')
        # A browser administrator must not redefine host-controlled storage, SSH
        # or network trust boundaries by importing a file. New machines use the CLI.
        current=backup.catalog()
        for name in ('volumes.json','webssh-targets.json','eagle-env.json','mediamtx.yml'):
            if current.get(name)!=files.get(name):
                if name=='mediamtx.yml':
                    import yaml
                    def core(f):
                        cfg=yaml.safe_load(f.get(name,b'{}'))
                        return {k:v for k,v in cfg.items() if k!='paths'}
                    if core(files)==core(current):continue
                raise state.Error('Deployment settings differ. Restore the trusted file locally with restore.sh.')
        before=backup.pack(phrase,files=current)
        folder=db.ROOT/'.eagle-rollback'
        folder.mkdir(exist_ok=True,mode=0o700)
        if folder.is_symlink():raise state.Error('Invalid rollback directory.')
        rollback='before-'+time.strftime('%Y%m%d-%H%M%S')+'-'+os.urandom(3).hex()+'.eagle'
        state.atomic(folder/rollback,before)
        for account in web.users():webssh.invalidate(account)
        backup.restore(files,online=True)
        if 'tls/server.crt' in files:
            h.connection.context.load_cert_chain(db.ROOT/'tls/server.crt',db.ROOT/'tls/server.key')
        return h.reply(dict(ok=True,rollback=rollback))
    finally:backup.GATE.release()


def range_inputs(q):
    from . import range_export
    camera=q.get('camera');begin,end=range_export.interval(camera,q.get('begin'),q.get('end'))
    data=playback({'camera':camera,'volume':'*','begin':math.floor(begin),'end':math.ceil(end)})
    if data.get('offline'):raise state.Error('Some recording storage is offline. Restore it before exporting.')
    def file_for(c):return recording_file(c['volume'],camera,day(int(c['at'])),c['file'])
    return camera,begin,end,data['clips'],file_for

def dispatch(h,web):
    u=urllib.parse.urlsplit(h.path)
    path=u.path
    if h.role!='admin' and not ((h.command=='GET' and ((h.role in ('operator','viewer') and path=='/api/eagle/regional') or
                                  (h.role=='operator' and path in ('/api/eagle/status','/api/eagle/day','/api/eagle/clip','/api/eagle/frames','/api/eagle/event-clip','/api/eagle/export-range-plan','/api/eagle/export-range-download')))) or
                                  (h.role=='operator' and h.command=='POST' and path=='/api/eagle/export-range')):
        return h.reply({'error':'Administrator required.'},403)
    try:
        webssh.origin(h,required=h.command=='POST')
    except webssh.Problem as e:return h.reply({'error':str(e)},403)
    try:
        if h.command=='GET':
            q=dict(urllib.parse.parse_qsl(u.query,max_num_fields=6))
            if path=='/api/eagle/regional':return h.reply(regional.public(admin=h.role=='admin'))
            if path=='/api/eagle/sftp-archive':return h.reply(dict(settings=sftp_service.settings(),status=sftp_service.status()))
            if path=='/api/eagle/alarm-settings':return h.reply(alarm_rules.settings())
            if path=='/api/eagle/alarms':
                try:limit=int(q.get('limit','250'))
                except ValueError:raise state.Error('Invalid alarm limit.')
                return h.reply(alarm_rules.recent(q.get('camera',''),q.get('ack','all'),limit))
            if path=='/api/eagle/alert-preferences':return h.reply(alerts.preferences(h.user))
            if path=='/api/eagle/alert-groups':
                try:limit=int(q.get('limit','100'))
                except ValueError:raise state.Error('Invalid alert group limit.')
                return h.reply(alerts.groups(h.user,limit,q.get('mode','unread')!='history'))
            if path=='/api/eagle/alert-group-entries':
                try:ident=int(q.get('id','0'));at=float(q.get('at','0'));limit=int(q.get('limit','50'));offset=int(q.get('offset','0'))
                except ValueError:raise state.Error('Invalid alert group page.')
                return h.reply(alerts.entries(h.user,ident,at,limit,offset,q.get('mode')=='unread'))
            if path=='/api/eagle/alerts':
                try:limit=int(q.get('limit','100'))
                except ValueError:raise state.Error('Invalid alert limit.')
                return h.reply(alerts.unread(h.user,limit))
            if path=='/api/eagle/alert-history':
                try:limit=int(q.get('limit','10'))
                except ValueError:raise state.Error('Invalid alert history limit.')
                return h.reply(alerts.history(h.user,limit))
            if path=='/api/eagle/system-alert-history':
                try:limit=int(q.get('limit','50'));offset=int(q.get('offset','0'))
                except ValueError:raise state.Error('Invalid system alert history page.')
                return h.reply(alerts.system_history(limit,offset))
            if path=='/api/eagle/system-alarms':
                recent=[r for category in ('system','network','ai') for r in diagnostics.recent(limit=250,category=category)]
                recent.sort(key=lambda r:r.get('at',0),reverse=True)
                return h.reply([r for r in recent if str(r.get('event','')).startswith(('signal_','lens_','storage_smart_')) or r.get('event') in ('recording_storage_error','event_storage_unavailable','watchdog_restart','archive_worker_start_failed','ai_backend_fallback')][:60])
            if path=='/api/eagle/disk-health':
                return h.reply(storage_monitor.snapshot(q.get('volume','')))
            if path=='/api/eagle/diagnostics':
                try:
                    limit=int(q.get('limit','250'))
                    page=diagnostics.recent_page(q.get('source',''),q.get('level',''),limit=limit,category=q.get('category','all'))
                except ValueError as e:raise state.Error('Invalid log limit or category.') from e
                return h.reply(dict(settings=diagnostics.settings(),resources=diagnostics.resources(),**page))
            if path=='/api/eagle/semantic':return h.reply(semantic.public())
            if path=='/api/eagle/models':return h.reply(model_catalog.catalog())
            if path=='/api/eagle/trajectory':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                cam,vol,ident=q['camera'],q['volume'],q['id']
                if cam not in state.cameras() or not identities.valid_id(ident):return h.reply({'error':'Choose a registered event.'},400)
                with identities.index(False) as c:
                    if c is not None and identities.deleted_at(c,cam,vol,ident,'base') is not None:return h.reply({'samples':[]})
                return h.reply(trajectory.read(cam,vol,ident,float(q['at']),float(q['begin']),float(q['end'])))
            if path=='/api/eagle/recognition-library':return h.reply(identities.library())
            if path=='/api/eagle/reanalysis':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                r=deferred.reanalysis_status(q.get('id'))
                r['result']=event_value(r['result'],r['volume'],identities.public_index()) if r['result'] else None
                return h.reply(r)
            if path=='/api/eagle/recognition-image':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                img=identities.photos(q.get('id',''),q.get('profile',''))
                return h.send_data(200,img,'image/jpeg') if img else h.reply({'error':'Preview unavailable.'},404)
            if path=='/api/eagle/disks':return h.reply(local_disks())
            if path=='/api/eagle/nas':return h.reply(nas.scan())
            if path=='/api/eagle/mounts':return h.reply(mount_list(q.get('nas')==['1']))
            if path=='/api/eagle/status':
                drives=state.volumes()
                if h.role=='operator':return h.reply(dict(volumes=[dict(name=r['name'],available=r['available']) for r in drives],policy={'volume':state.policy()['volume']}))
                from . import data_store
                return h.reply(dict(policy=state.policy(),status=state.status(),data_store=data_store.status(),outputIP=db.read("panel-settings.json",{}).get("interfaces",{}).get("outputIP"),gpt=bool(os.getenv("OPENAI_API_KEY")),volumes=drives,backup=backup.schedule()))
            if path=='/api/eagle/day':
                result=playback(q)
                if h.role!='admin':
                    result.pop('deleted',None)
                    for row in result['events']:
                        if row['label']=='face':row['description']='Face detected'
                        for key in ('display_name','detail','nearby','recognition_id','image_available','portrait_profile','can_name','event_id','parent_event_id','sample_at','portrait_quality','review_only'):
                            row.pop(key,None)
                return h.reply(result)
            if path=='/api/eagle/frames':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                return h.reply(frame_positions(q))
            if path=='/api/eagle/export-range-plan':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                from . import range_export
                camera,begin,end,clips,file_for=range_inputs(q)
                if not range_export._GATE.acquire(blocking=False):raise state.Error('Another export is running.')
                try:
                    with range_export.selected(camera,begin,end,clips,file_for) as (_,summary):return h.reply(summary)
                finally:range_export._GATE.release()
            if path=='/api/eagle/export-range-download':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                from . import range_export
                return range_export.download(h,q.get('token',''))
            if path=='/api/eagle/clip':return send_clip(h,q)
            if path=='/api/eagle/event-clip':
                return h.reply({'error':'Short clips were removed. Open the original recording at the event timestamp.'},410)
        elif h.command=='POST':
            if h.headers.get('X-Camera-Panel')!='1' or h.headers.get_content_type()!='application/json':
                return h.reply({'error':'Invalid request.'},403)
            n=int(h.headers.get('Content-Length','0'))
            if not 0<n<=(12*1024*1024 if path=='/api/eagle/backup' else 128*1024 if path=='/api/eagle/alarm-settings' else 16384):raise state.Error('Invalid request size.')
            data=json.loads(h.rfile.read(n))
            if not isinstance(data,dict):raise state.Error('Invalid request.')
            if path=='/api/eagle/export-range':
                if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                if not h.web_identity or h.web_identity!=webssh.identity(h.user,web.users().get(h.user)):
                    return h.reply({'error':'Sign in again.'},403)
                from . import range_export
                camera,begin,end,clips,file_for=range_inputs(data)
                return h.reply(range_export.prepare(h.user,camera,begin,end,data.get('mode'),clips,file_for,data.get('acceptedGap',0),data.get('acceptedLoss',0)))
            if path=='/api/eagle/nas-shares':
                try:return h.reply(nas.shares(data))
                except ValueError as e:return h.reply({'error':str(e)},400)
            if path=='/api/eagle/smart-search':
                if not h.web_identity or h.web_identity!=webssh.identity(h.user,web.users().get(h.user)):
                    return h.reply({'error':'Sign in again.'},403)
                return h.reply(semantic.smart_search_plan(data))
            if path=='/api/eagle/summary':
                if not h.web_identity or h.web_identity!=webssh.identity(h.user,web.users().get(h.user)):
                    return h.reply({'error':'Sign in again.'},403)
                return h.reply(gpt_summary(data))
            with web.LOCK:
                if not h.web_identity or h.web_identity!=webssh.identity(h.user,web.users().get(h.user)):
                    return h.reply({'error':'Sign in again.'},403)
                if path=='/api/eagle/regional':
                    try:regional.configure(data)
                    except ValueError as e:return h.reply({'error':str(e)},400)
                    diagnostics.log('system','regional_settings_changed',h.user);return h.reply(regional.public(admin=True))
                if path=='/api/eagle/alert-preferences':return h.reply(alerts.set_preferences(h.user,data.get('disabled'),data.get('muted_signal_cameras')))
                if path=='/api/eagle/alert-group-clear':return h.reply(alerts.dismiss_group(h.user,data.get('id'),data.get('at')))
                if path=='/api/eagle/alert-group-read':return h.reply(alerts.mark_group_read(h.user,data.get('id'),data.get('at')))
                if path=='/api/eagle/alert-read':return h.reply(alerts.mark_read(h.user,data.get('id'),data.get('at')))
                if path=='/api/eagle/alert-dismiss':return h.reply(alerts.dismiss(h.user,data.get('id'),data.get('at')))
                if path=='/api/eagle/alert-clear':
                    if data.get('confirmed') is not True:raise state.Error('Confirm clearing alerts.')
                    return h.reply(alerts.dismiss_all(h.user))
                if path=='/api/eagle/disk-health':return h.reply(storage_monitor.request(data.get('volume','')))
                if path=='/api/eagle/sftp-archive':return h.reply(sftp_service.configure(data))
                if path=='/api/eagle/alarm-settings':return h.reply(alarm_rules.configure(data))
                if path=='/api/eagle/alarm-ack':return h.reply(alarm_rules.acknowledge(data.get('id'),h.user))
                if path=='/api/eagle/diagnostics':
                    cfg=diagnostics.configure(data);diagnostics.log('system','log_settings_changed',h.user);return h.reply(cfg)
                if path=='/api/eagle/semantic':
                    if data.get('action')=='test':return h.reply({'result':semantic.request(semantic.config())})
                    return h.reply(semantic.save(data))
                if path=='/api/eagle/models':return h.reply(model_catalog.change(data))
                if path=='/api/eagle/reanalysis':
                    if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                    return h.reply(deferred.request_reanalysis(data))
                if path=='/api/eagle/recognition-library':
                    if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                    return h.reply(identities.change(data))
                if path=='/api/eagle/delete-event':
                    if not isinstance(h.connection,ssl.SSLSocket):return h.reply({'error':'Use HTTPS.'},403)
                    return h.reply(delete_event(data))
                if path=='/api/eagle/backup':return archive(h,data,web)
                if path=='/api/eagle/settings' and data.get('action')=='verify-native-rtsp':
                    import universal
                    return h.reply(universal.verify_registered(data.get('camera'),state.cameras()))
                if path=='/api/eagle/settings' and data.get('action')=='osd':return h.reply(overlay(data))
                if path=='/api/eagle/settings' and data.get('action')=='channel-name':return h.reply(channel_name(data))
                if path=='/api/eagle/settings' and data.get('action')=='mount-device':return h.reply(mount_device(data))
                if path=='/api/eagle/settings' and data.get('action')=='destination':return h.reply(destination(data))
                if path=='/api/eagle/settings' and data.get('action')=='remove-volume':
                    result=state.unregister(data['name']);diagnostics.log('storage','volume_removed',data['name']);return h.reply(result)
                if path=='/api/eagle/settings':
                    result=state.change(data);diagnostics.log('system','policy_changed',str(data.get('action',''))+' by '+h.user);return h.reply(result)
        return h.reply({'error':'Not found.'},404)
    except state.Error as e:return h.reply({'error':str(e)},400)
    except Exception:return h.reply({'error':'Check the data, storage and file permissions.'},400)


def periodic(lock):
    while True:
        try:
            with lock:
                if backup.GATE.acquire(False):
                    try:backup.automatic();identities.prune()
                    finally:backup.GATE.release()
        except Exception:pass
        time.sleep(60)

def mount_list(nas=False):
    import subprocess
    def output(cmd):
        try:return subprocess.run(cmd,timeout=5,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,errors='replace').stdout
        except (OSError,subprocess.TimeoutExpired):return ''
    items=[]
    def allowed(p):
        return p.startswith(('/media/','/mnt/','/srv/','/run/media/','/storage/','/data/')) or p in ('/data','/recordings','/storage','/mnt','/media')
    for line in output(['findmnt','-rn','-o','TARGET,FSTYPE']).splitlines():
        if len(line.split())!=2:continue
        p,kind=line.split()
        p=p.replace(r'\x20',' ')
        if allowed(p) and storage_health.storage_kind(kind)==('network' if nas else 'local'):
            items.append(dict(path=p,label=p+' · '+kind,mounted=True,kind='network' if nas else 'local'))
    if nas:
        for line in output(['findmnt','--fstab','-rn','-t','nfs,nfs4,cifs,smb3','-o','TARGET,FSTYPE']).splitlines():
            if len(line.split())!=2:continue
            p,kind=line.split()
            p=p.replace(r'\x20',' ')
            if allowed(p) and not any(x['path']==p for x in items):
                items.append(dict(path=p,label=p+' · '+kind,mounted=False,kind='network'))
        message='Mounted network shares and approved fstab entries. Use Find NAS to discover new servers.'
    else:message='Mounted local data disks. Registration creates an Eagle volume marker.'
    return dict(items=items,message=message)

def destination(data):
    import subprocess
    path=data.get('path')
    if not isinstance(path,str) or Path(path).resolve()!=Path(path):raise state.Error('Invalid path.')
    mounted=data.get('mounted')
    if type(mounted) is not bool:raise state.Error('Invalid storage state.')
    # Older callers did not choose a storage kind; accept an actual approved mounted
    # local or network path, but connect only an approved network fstab entry.
    candidates=mount_list(True)['items']+(mount_list(False)['items'] if mounted else [])
    if not any(i.get('path')==path and i.get('mounted') is mounted for i in candidates):
        raise state.Error('Destination changed. Refresh the list.')
    if mounted:
        name=data.get('name')
        if not isinstance(name,str) or name in db.read('volumes.json',{}):raise state.Error('Choose a new volume ID.')
        return dict(path=state.register(name,path))
    try:subprocess.run(['mount','--',path],capture_output=True,check=True,timeout=12)
    except (OSError,subprocess.SubprocessError):raise state.Error('Mount failed. Check host permissions and fstab.')
    return dict(connected=True)

def channel_name(data):
    n=data.get('camera')
    name=data.get('name')
    if not isinstance(n,str) or n not in state.cameras() or not isinstance(name,str):
        raise state.Error('Select a registered camera.')
    name=name.strip()
    if len(name)>48 or any(ord(c)<32 or 127<=ord(c)<=159 for c in name):
        raise state.Error('Use up to 48 printable characters.')
    cfg=db.read('panel-settings.json',{})
    names=cfg.setdefault('channel_names',{})
    if name:names[n]=name
    else:names.pop(n,None)
    db.save('panel-settings.json',cfg)
    diagnostics.log(n,'channel_name_changed',name or n.upper())
    return names


def overlay(data):
    n=data.get('camera')
    title=data.get('title')
    if n not in state.cameras() or not isinstance(title,str) or len(title)>48 or data.get('position') not in ('left','center') or any(type(data.get(k))!=bool for k in ('name','clock')):
        raise state.Error('Check overlay settings.')
    cfg=db.read('panel-settings.json',{})
    entries=cfg.setdefault('overlays',{})
    entries[n]={k:data[k] for k in ('title','name','clock','position')}
    db.save('panel-settings.json',cfg)
    return entries

def gpt_summary(data):
    # Only aggregate object counts leave the recorder, on explicit admin action.
    import http.client,collections
    key=os.getenv('OPENAI_API_KEY','')
    if not key:raise state.Error('Configure OPENAI_API_KEY in the web service environment.')
    end=int(time.time())
    volume=state.policy()['volume']
    counts=collections.Counter()
    for cam in state.cameras():
        for stamp in {day(end),day(end-86400)}:
            folder=state.directory(volume,'events',cam)
            log=folder/(stamp+'.jsonl')
            if not log.is_file() or log.is_symlink():continue
            with log.open('rb') as src:
                for line in src:
                    try:
                        e=json.loads(line)
                        if end-86400<=e['at']<=end and e['label'] in state.CLASSES:counts[e['label']]+=1
                    except (ValueError,KeyError,TypeError):continue
    if not counts:return dict(summary='No detections in the last 24 hours. No API call made.')
    payload=dict(model=os.getenv('EAGLE_GPT_MODEL','gpt-4.1-mini'),store=False,max_output_tokens=320,
                 input='Summarize these 24-hour NVR detection counts in three concise sentences. Counts can include repeats. Do not infer identities or threats. '+json.dumps(counts))
    c=http.client.HTTPSConnection('api.openai.com',timeout=20)
    try:
        c.request('POST','/v1/responses',json.dumps(payload),{'Authorization':'Bearer '+key,'Content-Type':'application/json'})
        r=c.getresponse()
        if r.status!=200:raise state.Error('GPT API returned HTTP '+str(r.status))
        result=json.loads(r.read(1048576))
        answer=' '.join(t['text'] for item in result['output'] for t in item.get('content',[]) if t.get('type')=='output_text')
        if not answer:raise state.Error('No summary returned.')
        return dict(summary=answer)
    except (OSError,http.client.HTTPException):raise state.Error('Could not reach GPT API.')
    finally:c.close()

def local_disks():
    import subprocess,hashlib
    cmd=['lsblk','-Jb','-o','NAME,TYPE,SIZE,ROTA,TRAN,MODEL,SERIAL,RO,FSTYPE,UUID,MOUNTPOINTS']
    try:devices=json.loads(subprocess.check_output(cmd,timeout=6))['blockdevices']
    except (OSError,subprocess.SubprocessError,ValueError):return []
    def walk(dev):
        yield dev
        for child in dev.get('children',[]):yield from walk(child)
    items=[]
    for disk in devices:
        if disk['type']!='disk' or not disk['size']:continue
        nodes=list(walk(disk))
        system=any(m and (m in ('/','/home','/var','/usr','/boot','[SWAP]') or m.startswith('/boot/')) for n in nodes for m in n['mountpoints'])
        for dev in nodes[1:] or [disk]:
            if dev['type'] not in ('disk','part'):continue
            path='/dev/'+dev['name']
            mounts=[x for x in dev['mountpoints'] if x]
            blocked=system or dev['ro'] or disk['ro'] or bool(dev.get('children')) or dev['fstype'] in ('swap','crypto_LUKS','LVM2_member','linux_raid_member')
            key=hashlib.sha256(json.dumps([disk['serial'],disk['size'],dev['uuid'],path,dev['size']],sort_keys=True).encode()).hexdigest()
            items.append(dict(model=disk['model'] or disk['name'],device=path,bus=disk['tran'] or '',size=disk['size'],partition=dev['size'],fs=dev['fstype'] or 'Unformatted',mounts=mounts,blocked=bool(blocked),system=system,key=key))
    return items

def mount_device(data):
    import subprocess
    target=next((x for x in local_disks() if x['key']==data.get('key')),None)
    if not target or target['blocked'] or target['mounts'] or target['fs'] not in ('ext4','exfat','xfs','btrfs','ntfs'):
        raise state.Error('Device is unavailable. Refresh disks.')
    try:subprocess.run(['udisksctl','mount','--no-user-interaction','-b',target['device']],timeout=20,capture_output=True,check=True)
    except (OSError,subprocess.SubprocessError):raise state.Error('Host did not allow mounting. Mount the disk on the host and refresh.')
    return dict(mounted=True)
