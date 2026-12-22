"""Low-priority, local post-processing of recorded person and vehicle events."""
import contextlib
from dataclasses import dataclass
from functools import lru_cache
import bisect
import json
import math
import os
import re
import sqlite3
import stat
import subprocess
import time

import credentials as db
from . import diagnostics, identities, recognition, state, data_store
from .detection_schedule import HELPERS
from .video_decode import vaapi_args

LOOKBACK = 900              # Covers the longest supported recording segment.
MIN_DELAY = 12
JOB_TTL = 900
MAX_PENDING = 256
IDLE_EXIT = 60
MODEL_IDLE = 45
FRAME_OFFSETS = (.15, 1.25, 2.5, 3.85, 5.15)
ACTIONS = {'face':recognition.Faces,'license_plate':recognition.Plates}
gpu_retry = 0
CLIP = re.compile(r'(\d{10})-(\d{6})\.mp4', re.ASCII)


@dataclass(frozen=True)
class Job:
    id: str
    camera: str
    volume: str
    captured: float
    kind: str
    box: tuple
    deadline: float
    manual: bool=False
    focus: float|None=None
    generation: str=""


def accepts(cfg,cam,at):
    if cam not in cfg['record'] or cam in cfg['paused']:
        return False
    return state.mode(cfg,cam) != 'schedule' or state.scheduled(cfg,cam,at)


def submit(cfg,cam,volume,event,at):
    kind=next((kind for kind,labels in HELPERS.items()
               if event['label'] in labels and kind in cfg['labels']),None)
    event_id=event.get('event_id')
    if not kind or not accepts(cfg,cam,at) or cam in state.policy()['paused'] or not identities.valid_id(event_id):
        return False
    with identities.index(timeout=.08) as c:
        c.execute('begin immediate')
        if any(identities.deleted_at(c,cam,volume,event_id,k) is not None for k in ('base','enrichment')):
            return False
        # Bound persisted work even across repeated starts; preserve base events.
        pending=c.execute("select count(*) from enrichment_jobs where status='pending'").fetchone()[0]
        if pending>=MAX_PENDING:
            return False
        c.execute('insert or ignore into enrichment_jobs values(?,?,?,?,?,?,?,?,?)',
                  (event_id,cam,volume,at,kind,json.dumps(event['box']),at+MIN_DELAY,at+JOB_TTL,'pending'))
    return True


def has_pending():
    with identities.index(False,timeout=.08) as c:
        return c is not None and bool(c.execute(
            "select 1 from enrichment_jobs where status='pending' limit 1").fetchone())


def has_due(now):
    """A sleeping worker is only restarted once some persisted job needs work."""
    with identities.index(False,timeout=.08) as c:
        return c is not None and bool(c.execute(
            "select 1 from enrichment_jobs where status='pending' and (next_try<=? or deadline<=?) limit 1",(now,now)).fetchone())


def apply_notices(channels,seen,now):
    """Wake relevant retry slots once the corresponding segment has been closed."""
    for cam in channels:
        if not state.CHANNEL.fullmatch(cam):continue
        marker=db.ROOT/('.eagle-archive-ready-'+cam)
        try:
            st=marker.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size>1024 or seen.get(cam)==st.st_mtime_ns:continue
            event=json.loads(marker.read_text())
            start,closed=float(event['start']),float(event['closed'])
            if not 0<=closed-start<=1200 or closed>now+5:continue
            with identities.index(False,timeout=.08) as c:
                if c is not None:
                    c.execute("""update enrichment_jobs set next_try=min(next_try,max(captured+?,?))
                                 where status='pending' and camera=? and captured>=? and captured<=?""",
                              (MIN_DELAY,closed+5,cam,start-6,closed))
            seen[cam]=st.st_mtime_ns
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error,state.Error):continue


def ready(now):
    with identities.index() as c:
        c.execute("""update enrichment_jobs set status='no_footage'
                     where status='pending' and deadline<=?""",(now,))
        # Retain dismissed jobs throughout the explicit reanalysis window.
        c.execute("delete from enrichment_jobs where captured<? and deadline<? and status!='pending'",(now-identities.WINDOW,now))
        c.execute("delete from enrichment_generation where job_id not in (select id from enrichment_jobs)")
        c.execute("delete from enrichment_reanalysis where job_id not in (select id from enrichment_jobs where status='pending')")
        row=c.execute("""select j.id,j.camera,j.volume,j.captured,j.kind,j.box,j.deadline,
                                r.job_id is not null,r.focus,coalesce(g.token,'')
                         from enrichment_jobs j left join enrichment_reanalysis r on r.job_id=j.id
                         left join enrichment_generation g on g.job_id=j.id
                         where j.status='pending' and j.next_try<=?
                         order by j.next_try,j.captured limit 1""",(now,)).fetchone()
    if row is None:return None
    ident,cam,vol,at,kind,box,deadline,manual,focus,generation=row
    return Job(ident,cam,vol,at,kind,tuple(json.loads(box)),deadline,bool(manual),focus,generation)


def request_reanalysis(data,now=None):
    """Queue a recent stored face job; never accept arbitrary filenames or images."""
    now=time.time() if now is None else now
    ident=data.get('id')
    if not identities.valid_id(ident):raise state.Error('Choose a recorded face or person event.')
    with identities.index() as c:
        c.execute('begin immediate')
        row=c.execute("select camera,volume,captured,kind,status from enrichment_jobs where id=?",(ident,)).fetchone()
        if not row:raise state.Error('No recent recognition job exists for this event.')
        cam,volume,at,kind,status=row
        if kind!='face' or data.get('camera')!=cam or data.get('volume')!=volume:raise state.Error('Choose the original person or face event.')
        if identities.deleted_at(c,cam,volume,ident,'base') is not None:
            raise state.Error('The original AI event was deleted.')
        if not 0<=now-at<identities.WINDOW:raise state.Error('Face reanalysis is limited to the recent portrait retention window.')
        if cam not in state.cameras() or cam in state.policy()['paused']:raise state.Error('Enable the registered camera before reanalysis.')
        if 'face' not in state.policy()['labels']:raise state.Error('Enable face recognition in AI Settings.')
        state.volume(volume)
        focus=data.get('focus')
        if focus is not None and (type(focus) not in (float,int) or not math.isfinite(focus) or abs(focus-at)>30 or focus>now):
            raise state.Error('Pause within 30 seconds of the event to use the current frame.')
        if status=='pending':return {'id':ident,'status':'pending'}
        if c.execute("select count(*) from enrichment_jobs where status='pending'").fetchone()[0]>=MAX_PENDING:raise state.Error('Recognition queue is full; retry later.')
        # Only an explicit retry may undo an enrichment dismissal. A base deletion is permanent.
        c.execute("delete from event_tombstones where camera=? and volume=? and event_id=? and kind='enrichment'",(cam,volume,ident))
        import secrets
        c.execute("insert or replace into enrichment_generation values(?,?)",(ident,secrets.token_hex(16)))
        c.execute("insert or replace into enrichment_reanalysis values(?,?,?)",(ident,now,focus))
        c.execute("update enrichment_jobs set status='pending', next_try=?,deadline=? where id=?",(now,now+JOB_TTL,ident))
    return {'id':ident,'status':'pending'}

def reanalysis_status(ident):
    if not identities.valid_id(ident):raise state.Error('Invalid event.')
    with identities.index(False) as c:
        if c is None:raise state.Error('No recent recognition job.')
        row=c.execute("select status,camera,volume,captured from enrichment_jobs where id=?",(ident,)).fetchone()
        if row is None:raise state.Error('No recent recognition job.')
        r=c.execute("select data from enrichment_results where job_id=?",(ident,)).fetchone()
        return dict(id=ident,status=row[0],camera=row[1],volume=row[2],at=row[3],result=json.loads(r[0]) if r else None)


def current_job(c,job):
    """A removed or superseded in-flight job cannot publish or retry."""
    row=c.execute("""select j.status,coalesce(g.token,'') from enrichment_jobs j
                     left join enrichment_generation g on g.job_id=j.id
                     where j.id=? and j.camera=? and j.volume=?""",
                  (job.id,job.camera,job.volume)).fetchone()
    return bool(row and row==('pending',job.generation) and
                all(identities.deleted_at(c,job.camera,job.volume,job.id,k) is None for k in ('base','enrichment')))


def finish(job,status,result=None,crop=b'',vector=None):
    if job.camera in state.policy()['paused']:
        status,result='disabled',None
    with identities.index() as c:
        c.execute('begin immediate')
        if not current_job(c,job):return
        prior=c.execute("select data from enrichment_results where job_id=?",(job.id,)).fetchone()
        old=json.loads(prior[0]) if prior else None
        old_id=old.get('recognition_id') if old else None
        if old:
            # Unknown event portraits can improve, but confirmed identities and consent remain intact.
            linked=c.execute("select name from face_links where id=?",(old_id,)).fetchone() if old_id else None
            known=(linked[0] if linked else old.get('face_name',''))
            if not result or (known and known!=result.get('face_name','')) or float(old.get('portrait_quality',-1))>=float(result.get('portrait_quality',-1)):
                result=None;status='no_improvement'
        if result is not None:
            payload=dict(result,parent_event_id=job.id,at=job.captured)
            eid=identities.store_crop(c,job.kind,payload,crop,vector,job.captured)
            if job.kind=='face' and not eid:
                result=None;status='no_improvement' if old else 'no_match'
            else:
                if eid:payload['recognition_id']=eid
                c.execute('insert into enrichment_results values(?,?,?,?,?) on conflict(job_id) do update set data=excluded.data',
                          (job.id,job.camera,job.volume,job.captured,json.dumps(payload)))
                if old_id and eid and old_id!=eid:
                    c.execute("delete from crops where id=? and not exists(select 1 from face_links where id=?) and coalesce(match_name,'')=''",(old_id,old_id))
        c.execute('update enrichment_jobs set status=? where id=?',(status,job.id))
        c.execute('delete from enrichment_reanalysis where job_id=?',(job.id,))
    # Report outcome after SQLite commit. Keep names, plate text, crops and embeddings
    # exclusively in the recognition library; syslog metadata contains no identities.
    if status in ('matched','candidate','no_match','no_improvement'):
        diagnostics.log(job.camera,'recognition_result',job.kind.replace('_',' ')+' · '+status.replace('_',' '))


def retry(job,now,waiting_for_segment=False):
    with identities.index() as c:
        c.execute('begin immediate')
        if not current_job(c,job):return
        c.execute("""update enrichment_jobs set next_try=?
                     where id=? and status='pending'""",(now+(max(30,min(60,(now-job.captured)/4)) if waiting_for_segment else max(12,min(30,(now-job.captured)/4))),job.id))


def events(cam,volume,begin,end):
    with identities.index(False) as c:
        if c is None:return [],{}
        rows=[json.loads(row[0]) for row in c.execute(
            """select data from enrichment_results where camera=? and volume=? and captured>=? and captured<?
               order by captured desc limit 10000""",(cam,volume,begin,end))]
        statuses=dict(c.execute(
            """select id,status from enrichment_jobs where camera=? and volume=? and captured>=? and captured<?""",
            (cam,volume,begin,end)))
    return rows,statuses


def queue_stats(now):
    with identities.index(False,timeout=.08) as c:
        if c is None:return {'pending':0,'oldest_seconds':0}
        count,oldest=c.execute("select count(*),min(captured) from enrichment_jobs where status='pending'").fetchone()
    return {'pending':count,'oldest_seconds':max(0,round(now-oldest)) if oldest is not None else 0}


@lru_cache(maxsize=128)
def directory_index(folder,dev,ino,changed):
    rows=[]
    for entry in folder.iterdir():
        match=CLIP.fullmatch(entry.name)
        if match:rows.append((int(match[1])+int(match[2])/1e6,entry))
    rows.sort()
    return tuple(rows),tuple(t for t,_ in rows)


def sources(cam,volumes,target,now):
    """Return a quiet local MP4 covering the offset; never open RTSP."""
    candidates=[]
    for volume in dict.fromkeys(volumes):
        for stamp in {time.strftime('%Y%m%d',time.gmtime(t)) for t in (target,target-LOOKBACK)}:
            for prefix in (('video','ingest'),('video',)):
                try:
                    folder=state.directory(volume,*prefix,cam+'_main',stamp)
                    st=folder.stat()
                    rows,times=directory_index(folder,st.st_dev,st.st_ino,st.st_mtime_ns)
                    pos=bisect.bisect_right(times,target)
                    # Do not fall back to an earlier overlapping file from this
                    # folder while a newer one that covers the event is active.
                    if not pos:continue
                    start,entry=rows[pos-1]
                    if target-start>LOOKBACK:continue
                    info=entry.lstat()
                    if stat.S_ISREG(info.st_mode) and info.st_size>=1024 and target<=info.st_mtime<now-5:
                        candidates.append((start,entry,info.st_dev,info.st_ino))
                except (OSError,state.Error):
                    continue
    return max(candidates,key=lambda row:row[0],default=None)


def extract(candidate,target,max_width=1600):
    global gpu_retry
    if max_width not in (1600,1920):raise ValueError("Invalid archive decode width")
    import cv2
    import numpy as np
    start,path,dev,ino=candidate
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (info.st_dev,info.st_ino)!=(dev,ino):
            return None
        hw=vaapi_args() if time.monotonic()>=gpu_retry else []
        args=['ffmpeg','-nostdin','-loglevel','error','-protocol_whitelist','file',
              '-ss',f'{target-start:.3f}','-threads','1','-f','mov','-i',f'/proc/self/fd/{fd}',
              '-an','-frames:v','1','-filter_threads','1','-vf',f"scale='min(iw,{max_width})':-2",
              '-c:v','mjpeg','-threads','1','-f','image2pipe','pipe:1']
        if hw:
            try:
                pos=args.index('-i')
                p=subprocess.run(args[:pos]+hw+args[pos:],pass_fds=(fd,),capture_output=True,timeout=6)
                if p.returncode==0 and p.stdout:
                    frame=cv2.imdecode(np.frombuffer(p.stdout,dtype=np.uint8),cv2.IMREAD_COLOR)
                    if frame is not None:return frame
            except subprocess.TimeoutExpired:pass
            gpu_retry=time.monotonic()+300
        os.lseek(fd,0,os.SEEK_SET)
        p=subprocess.run(args,pass_fds=(fd,),capture_output=True,timeout=6)
        if p.returncode or not p.stdout:return None
        return cv2.imdecode(np.frombuffer(p.stdout,dtype=np.uint8),cv2.IMREAD_COLOR)
    finally:
        os.close(fd)


def inside(parent,child):
    if len(parent)!=4 or len(child)!=4:return False
    y,x,Y,X=parent
    a,b,c,d=child
    return (0<=a<c<=1 and 0<=b<d<=1 and X>x and Y>y
            and y-.06<=(a+c)/2<=Y+.06 and x-.06<=(b+d)/2<=X+.06
            and (c-a)*(d-b)<.60*(Y-y)*(X-x))


def match_key(kind,found):
    if kind=='license_plate':return identities.clean_plate(found.get('plate'))
    y,x,Y,X=found['box']
    return found.get('face_name') or (int((y+Y)*3),int((x+X)*3))


def face_offsets(job):
    if not job.manual:return FRAME_OFFSETS
    offsets=[-.5,0,.15,.4,.5,.65,.8,.9,1.1,1.25,1.3,1.5,1.8,2.5,3.85,5.15,-2.,3.,8.,10.]
    if job.focus is not None:
        t=job.focus-job.captured
        offsets=[t,t-.2,t+.2,t-.5,t+.5,t-.8,t+.8,t-1.,t+1.,t-1.4,t+1.4]
    return tuple(dict.fromkeys(round(x,3) for x in offsets if -30<=x<=30))[:24]

def same_face(a,b):
    na,nb=a.get('face_name',''),b.get('face_name','')
    if na or nb:return bool(na and na==nb)
    v,w=a.get('_vector'),b.get('_vector')
    if identities.vector_ok(v) and identities.vector_ok(w):
        norm=math.sqrt(sum(x*x for x in v)*sum(y*y for y in w))
        return norm>0 and sum(x*y for x,y in zip(v,w))/norm>=.55
    return match_key('face',a)==match_key('face',b)

def analyze_face(job,cfg,load,now):
    choices=[(job.captured+o,sources(job.camera,[job.volume,*state.pool(cfg)],job.captured+o,now)) for o in face_offsets(job)]
    if sum(c is not None for _,c in choices)<2:retry(job,now,waiting_for_segment=True);return
    engine=load(job.kind)
    if engine is None:retry(job,now);return
    groups=[];decoded=0
    focused=job.manual and job.focus is not None
    native=job.manual or job.box[2]-job.box[0]<.35 or job.box[3]-job.box[1]<.15
    def scan(samples):
        nonlocal decoded
        for target,candidate in samples:
            if candidate is None:continue
            try:frame=extract(candidate,target,1920) if native else extract(candidate,target)
            except (OSError,ValueError,subprocess.TimeoutExpired):continue
            if frame is None:continue
            decoded+=1
            infer=engine.infer_review if focused and hasattr(engine,'infer_review') else engine.infer
            found=[r for r in infer(frame) if r['label']=='face' and (focused or inside(job.box,r['box']))]
            if not found and not focused and hasattr(engine,'infer_roi'):
                found=[r for r in engine.infer_roi(frame,job.box) if r['label']=='face' and inside(job.box,r['box'])]
            seen=set()
            for hit in sorted(found,key=lambda r:r.get('_quality',r.get('score',0)),reverse=True):
                group=next((g for g in groups if same_face(g['best'],hit)),None)
                if group is None:
                    group={'best':hit,'quality':-1,'times':[],'crop':b'','at':target};groups.append(group)
                key=id(group)
                if key in seen:continue
                seen.add(key)
                quality=float(hit.get('_quality',hit.get('score',0)))
                group['times'].append(target)
                if quality>group['quality']:
                    crop=identities.crop_image(frame,hit['box'],engine.cv,face=True)
                    group.update(best=hit,quality=quality,crop=crop,at=target)
    def confirmations():
        return [] if focused else [g for g in groups if len(g['times'])>=2 and max(g['times'])-min(g['times'])>=.25]
    scan(choices)
    # A brief frontal look can fall in the gap between initial archive samples.
    if not job.manual and not groups:
        early=[job.captured+.50,job.captured+.80]
        scan([(t,sources(job.camera,[job.volume,*state.pool(cfg)],t,now)) for t in early])
    # Only a promising but as yet unconfirmed face triggers extra archive sampling.
    # This preserves the low steady-state cost and captures a brief frontal look.
    if not job.manual and groups and not confirmations():
        best=max(groups,key=lambda g:g['quality'])
        if best['quality']>=70:
            used=[t for t,_ in choices]
            more=[best['at']+offset for offset in (-.35,.35,.7)]
            scan([(t,sources(job.camera,[job.volume,*state.pool(cfg)],t,now)) for t in more
                  if job.captured-.5<=t<=job.captured+5.5 and all(abs(t-u)>.12 for u in used)])
    verified=confirmations()
    # One excellent frontal portrait is useful for human review, but never proof
    # of a named person's identity. Ambiguous grouped faces also require review.
    if verified or (job.manual and groups) or any(g['quality']>=85 and g['crop'] for g in groups):
        g=max(verified or groups,key=lambda g:(g['quality'],-abs(g['at']-(job.focus or job.captured))))
        hit=dict(g['best']);hit.pop('_quality',None);vector=hit.pop('_vector',None)
        confirmed=len(verified)==1 and len(groups)==1
        if not confirmed:hit.update(face_name='',similarity=None,description='Face candidate · profile only' if hit.get('review_only') else 'Unknown face · review')
        if hit.get('face_name'):vector=None
        hit.update(portrait_quality=g['quality'],sample_at=g['at'])
        finish(job,'matched' if confirmed else 'candidate',hit,g['crop'],vector);return
    if decoded<2:retry(job,now)
    else:finish(job,'no_match')

def analyze(job,cfg,load,now):
    if job.kind=='face':return analyze_face(job,cfg,load,now)
    choices=[(target,sources(job.camera,[job.volume,*state.pool(cfg)],target,now))
             for target in (job.captured+offset for offset in FRAME_OFFSETS)]
    if sum(candidate is not None for _,candidate in choices)<2:
        retry(job,now,waiting_for_segment=True)
        return
    engine=load(job.kind)
    if engine is None:
        retry(job,now)
        return
    accepted=set()
    decoded=0
    for target,candidate in [row for row in choices if row[1] is not None][:3]:
        try:frame=extract(candidate,target)
        except (OSError,ValueError,subprocess.TimeoutExpired):continue
        if frame is None:continue
        decoded+=1
        # Matching must repeat in separate recorded frames, never two boxes in one frame.
        once=set()
        infer=engine.infer_vehicle(frame,job.box) if isinstance(engine,recognition.Plates) else engine.infer(frame)
        for found in infer:
            if found['label']!=job.kind or not inside(job.box,found['box']):continue
            key=match_key(job.kind,found)
            if not key or key in once:continue
            once.add(key)
            if key in accepted:
                vector=found.pop('_vector',None)
                crop=identities.crop_image(frame,found['box'],engine.cv)
                finish(job,'matched',found,crop,vector)
                return
        accepted.update(once)
    if decoded<2:retry(job,now)
    else:finish(job,'no_match')


def run():
    os.nice(10)
    engines={}
    status={}
    cooldown={}
    last_use={}
    last_cleanup=0
    last_job=time.monotonic()

    def load(kind):
        if kind not in engines and time.monotonic()>=cooldown.get(kind,0):
            try:
                engines[kind]=ACTIONS[kind]()
                status[kind]='Ready · archive only'
            except Exception as exc:
                cooldown[kind]=time.monotonic()+90
                status[kind]='Unavailable: check recognition model or dependencies'
                diagnostics.log('ai','archive_recognition_unavailable',kind+' · '+type(exc).__name__,'warning')
        if kind in engines:last_use[kind]=time.monotonic()
        return engines.get(kind)

    # The runtime is the single supervisor; a lock also prevents a manual duplicate.
    import fcntl
    lock_fd=os.open(db.ROOT/'.eagle-enrichment.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(lock_fd,'r+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            started=time.monotonic()
            now=time.time()
            job=None
            try:
                cfg=state.policy()
                kinds=set(cfg['labels'])&set(ACTIONS)
                for kind in tuple(engines):
                    if kind not in kinds or started-last_use.get(kind,started)>=MODEL_IDLE:
                        engines.pop(kind,None);last_use.pop(kind,None)
                        status[kind]='Waiting for recorded events'
                # Avoid an SQLite write every idle poll if no database has ever been created.
                job=ready(now) if data_store.database_path('recognition-index.sqlite3').exists() else None
                if job is not None:
                    last_job=started
                    if (job.kind not in kinds or job.camera not in state.cameras()
                            or job.camera in cfg['paused']):
                        finish(job,'disabled')
                    else:analyze(job,cfg,load,now)
                elif started-last_job>=IDLE_EXIT and not has_due(now):
                    return  # Process exit releases model pools and working memory.
                if started-last_cleanup>5:
                    last_cleanup=started
                    db.save('eagle-enrichment-status.json',dict(at=now,recognition={
                        k:status.get(k,'Waiting for recorded events') for k in sorted(kinds)},
                        queue=queue_stats(now)))
            except recognition.RegionalOCRUnavailable as exc:
                status['license_plate']=str(exc)
                if job is not None:
                    with contextlib.suppress(OSError,sqlite3.Error,state.Error):retry(job,now)
                    diagnostics.log('ai','archive_recognition_unavailable',str(exc),'warning')
            except (OSError,sqlite3.Error,state.Error):
                pass  # Temporary local storage/SQLite contention; retry next poll.
            except Exception as exc:
                if job is not None:
                    with contextlib.suppress(OSError,sqlite3.Error,state.Error):retry(job,now)
                    diagnostics.log('ai','archive_recognition_error',type(exc).__name__,'warning')
            elapsed=time.monotonic()-started
            # One job at a time, with at least as much resting as processing time.
            time.sleep(max(2,elapsed) if job is not None else 3)


if __name__=='__main__':
    try:run()
    except KeyboardInterrupt:pass
