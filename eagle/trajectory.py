"""Bounded, private detection trajectories from existing inference samples only."""
import contextlib
import datetime
import fcntl
import json
import math
import os
import re
import stat
import time
from . import state

EVENT_ID=re.compile(r'[0-9a-f]{32}')
DAY=re.compile(r'[0-9]{8}')
SAMPLE_LABELS=set(state.CLASSES)-{'face','license_plate'}
MAX_BYTES=2*1024*1024
MAX_LINE=256
MAX_WINDOW=1200
MAX_DAYS=30
MAX_PRUNE=256
DIR_FLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
FILE_FLAGS=os.O_NOFOLLOW|os.O_NONBLOCK

def _number(value):
    try:return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)
    except OverflowError:return False

def _age(days):
    return min(MAX_DAYS,days) if type(days)==int and days>0 else MAX_DAYS

def _day(event_at):
    if not _number(event_at) or not 0<=event_at<=253402300799:
        raise state.Error('Invalid event timestamp.')
    day=time.strftime('%Y%m%d',time.gmtime(event_at))
    if not DAY.fullmatch(day):raise state.Error('Invalid event date.')
    return day

def _validate(camera,volume,event_id,event_at):
    if not isinstance(camera,str) or not state.CHANNEL.fullmatch(camera):
        raise state.Error('Invalid camera.')
    if not isinstance(volume,str) or not state.VOLUME.fullmatch(volume):
        raise state.Error('Invalid recording volume.')
    if not isinstance(event_id,str) or not EVENT_ID.fullmatch(event_id):
        raise state.Error('Invalid event ID.')
    return _day(event_at)

@contextlib.contextmanager
def _directory(volume,*parts,create=False):
    # Same volume/marker and layout as state.directory(); descend with nofollow
    # directory descriptors to prevent path substitution or symlink traversal.
    root=state.volume(volume,write=create)
    fd=os.open(root,DIR_FLAGS)
    try:
        for part in ('EagleAI',*parts):
            if not re.fullmatch(r'[A-Za-z0-9_-]+',part):raise state.Error('Invalid trajectory path.')
            if create:
                try:os.mkdir(part,0o700,dir_fd=fd)
                except FileExistsError:pass
            nxt=os.open(part,DIR_FLAGS,dir_fd=fd)
            os.close(fd);fd=nxt
        yield fd
    finally:os.close(fd)

def _regular(fd):
    s=os.fstat(fd)
    return stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and s.st_nlink==1 and not(s.st_mode&0o077)

def _exists(fd,name):
    try:os.stat(name,dir_fd=fd,follow_symlinks=False);return True
    except FileNotFoundError:return False

def _sample(row,at):
    if not _number(at):return None
    label=row.get('label');score=row.get('score');box=row.get('box')
    if not isinstance(label,str) or label not in SAMPLE_LABELS or not _number(score) or not 0<=score<=100:return None
    if not isinstance(box,(list,tuple)) or len(box)!=4 or not all(_number(x) for x in box):return None
    box=[round(max(0,min(1,x)),4) for x in box]
    if box[0]>=box[2] or box[1]>=box[3]:return None
    return dict(at=round(at,3),box=box,score=round(score),label=label)

def _append(fd,event_id,sample):
    # A deletion marker is written under the same day lock before unlinking.
    if _exists(fd,event_id+'.deleted'):return 'deleted'
    f=os.open(event_id+'.jsonl',os.O_CREAT|os.O_APPEND|os.O_WRONLY|FILE_FLAGS,0o600,dir_fd=fd)
    try:
        if not _regular(f):return 'blocked'
        line=(json.dumps(sample,separators=(',',':'),allow_nan=False)+'\n').encode()
        if len(line)>MAX_LINE or os.fstat(f).st_size+len(line)>MAX_BYTES:return 'full'
        if os.write(f,line)!=len(line):return 'blocked'
        return 'ok'
    finally:os.close(f)

def bind(track,volume,event_id,event_at):
    """Bind an existing visible track to the exact stored base event."""
    if not isinstance(volume,str) or not state.VOLUME.fullmatch(volume) or not isinstance(event_id,str) or not EVENT_ID.fullmatch(event_id):
        raise state.Error('Invalid event binding.')
    _day(event_at)
    track['trajectory']={'volume':volume,'event_id':event_id,'event_at':event_at,'last':None}
    return track['trajectory']

def capture(camera,tracks,now,visible,cfg):
    # Called only after an inference. Group saves by volume and day: no per
    # object model invocation, ffmpeg read, stat of media, or extra snapshots.
    groups={}
    expiry=now-_age(cfg.get('days',0))*86400
    for track in tracks.values():
        binding=track.get('trajectory')
        if not binding or binding.get('closed') or track.get('seen')!=now or track.get('label') not in visible:continue
        last=binding.get('last')
        if last is not None and now-last<1:continue
        if binding['event_at']<expiry:
            binding['closed']=True;continue
        sample=_sample(track,now)
        if sample is None:continue
        volume=binding['volume'];event_id=binding['event_id']
        day=_validate(camera,volume,event_id,binding['event_at'])
        groups.setdefault((volume,day),[]).append((binding,sample))
    if not groups:return 0
    try:
        if camera in state.policy().get('paused',[]):return 0
        current_volume=state.event_volume(cfg)
    except (OSError,state.Error):return 0
    written=0
    for (volume,day),items in groups.items():
        if volume!=current_volume:
            # The recorded event belongs to another disk; never migrate its samples.
            for binding,_ in items:binding['closed']=True
            continue
        try:
            with _directory(volume,'events',camera,'tracks',day,create=True) as folder:
                fcntl.flock(folder,fcntl.LOCK_EX|fcntl.LOCK_NB)
                for binding,sample in items:
                    try:
                        result=_append(folder,binding['event_id'],sample)
                        if result=='ok':binding['last']=now;written+=1
                        elif result in ('deleted','full','blocked'):binding['closed']=True
                    except OSError:continue # retries next actual inference; recording stays healthy
        except (OSError,state.Error):continue
    return written

def read(camera,volume,event_id,event_at,begin,end):
    """Read normalized box samples only; begin/end inclusive epoch seconds."""
    day=_validate(camera,volume,event_id,event_at)
    if not _number(begin) or not _number(end) or begin<0 or end<begin or end-begin>MAX_WINDOW:
        raise state.Error('Invalid trajectory time window (maximum 1200 seconds).')
    empty={'samples':[]}
    if event_at<time.time()-_age(state.policy().get('days',0))*86400:return empty
    try:
        with _directory(volume,'events',camera,'tracks',day) as folder:
            fcntl.flock(folder,fcntl.LOCK_SH)
            if _exists(folder,event_id+'.deleted'):return empty
            f=os.open(event_id+'.jsonl',os.O_RDONLY|FILE_FLAGS,dir_fd=folder)
            with os.fdopen(f,'rb') as src:
                if not _regular(src.fileno()) or os.fstat(src.fileno()).st_size>MAX_BYTES:return empty
                samples=[];last=None
                # Files are chronological, but reject invalid/malformed/unbounded rows.
                for line in src:
                    if len(line)>MAX_LINE or not line.endswith(b'\n'):continue
                    try:row=json.loads(line)
                    except (ValueError,UnicodeError):continue
                    if not isinstance(row,dict):continue
                    t=row.get('at')
                    if not _number(t) or t<event_at-.001:continue
                    if t<begin or t>end or last is not None and t-last<.999:continue
                    sample=_sample(row,t)
                    if sample is not None:samples.append(sample);last=t
                    if len(samples)>=MAX_WINDOW+2:break
                return {'samples':samples}
    except FileNotFoundError:return empty

def remove(camera,volume,event_id,event_at):
    """Tombstone before unlink; concurrent trajectory sampling cannot recreate it."""
    day=_validate(camera,volume,event_id,event_at)
    with _directory(volume,'events',camera,'tracks',day,create=True) as folder:
        fcntl.flock(folder,fcntl.LOCK_EX)
        marker=event_id+'.deleted'
        try:f=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|FILE_FLAGS,0o600,dir_fd=folder)
        except FileExistsError:
            f=os.open(marker,os.O_RDONLY|FILE_FLAGS,dir_fd=folder)
            try:
                if not _regular(f):raise state.Error('Unsafe trajectory marker.')
            finally:os.close(f)
        else:
            try:
                os.write(f,(str(event_at)+'\n').encode())
                os.fsync(f)
            finally:os.close(f)
        # Unlink only the exact UUID-named sidecar, never traverse a symlink.
        try:
            s=os.stat(event_id+'.jsonl',dir_fd=folder,follow_symlinks=False)
            if stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_uid==os.getuid():
                os.unlink(event_id+'.jsonl',dir_fd=folder)
        except FileNotFoundError:pass
        os.fsync(folder)

def _old(fd,name,cutoff,older_day=False):
    """Only own, regular, private files; exact event-time check on boundary day."""
    f=os.open(name,os.O_RDONLY|FILE_FLAGS,dir_fd=fd)
    with os.fdopen(f,'rb') as src:
        if not _regular(src.fileno()):return False
        if older_day:return True
        raw=src.readline(MAX_LINE+1)
        if not raw or len(raw)>MAX_LINE:return False
        try:t=float(raw) if name.endswith('.deleted') else json.loads(raw)['at']
        except (ValueError,TypeError,KeyError,UnicodeError):return False
        return _number(t) and t<cutoff

def prune(volume,days,now,limit=MAX_PRUNE):
    cutoff=now-_age(days)*86400
    boundary=_day(cutoff)
    deleted=0
    try:
        with _directory(volume,'events') as events:
            with os.scandir(events) as cameras:
                names=[e.name for e in cameras if state.CHANNEL.fullmatch(e.name) and e.is_dir(follow_symlinks=False)]
        for camera in names:
            try:
                with _directory(volume,'events',camera,'tracks') as tracks:
                    with os.scandir(tracks) as entries:
                        days_to_check=[e.name for e in entries if DAY.fullmatch(e.name) and e.name<=boundary and e.is_dir(follow_symlinks=False)]
                for day in days_to_check:
                    with _directory(volume,'events',camera,'tracks',day) as folder:
                        fcntl.flock(folder,fcntl.LOCK_EX|fcntl.LOCK_NB)
                        with os.scandir(folder) as entries:
                            for entry in entries:
                                if not re.fullmatch(r'[0-9a-f]{32}\.(jsonl|deleted)',entry.name):continue
                                try:
                                    if not entry.is_file(follow_symlinks=False) or not _old(folder,entry.name,cutoff,day<boundary):continue
                                    os.unlink(entry.name,dir_fd=folder);deleted+=1
                                    if deleted>=limit:return deleted
                                except (OSError,ValueError):continue
            except (OSError,state.Error):continue
    except (OSError,state.Error):pass
    return deleted

class Maintenance:
    def __init__(self):
        self.next=0
    def tick(self,cfg,now):
        if now<self.next:return
        self.next=now+3600
        budget=MAX_PRUNE
        try:rows=state.volumes()
        except (OSError,state.Error):return
        for row in rows:
            if not row.get('available'):continue
            budget-=prune(row['name'],cfg.get('days',0),now,budget)
            if budget<=0:
                self.next=now+60
                break
