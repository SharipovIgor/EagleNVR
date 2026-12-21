"""Space recovery for completed Eagle recordings only; never prune arbitrary user data."""
import heapq,os,re,stat,shutil,time
from pathlib import Path
from . import state,diagnostics

CAM=re.compile(r'cam[1-9][0-9]{0,5}_main')
DAY=re.compile(r'[0-9]{8}')
FILE=re.compile(r'[0-9]{10}-[0-9]{6}\.mp4')
RESERVE=512*1024*1024
TARGET=1024*1024*1024

def open_files(pid):
    """Fail closed if the recorder is running but its descriptors cannot be checked."""
    if not pid:return set()
    result=set()
    for p in Path('/proc',str(pid),'fd').iterdir():
        try:
            st=p.stat()
            if stat.S_ISREG(st.st_mode):result.add((st.st_dev,st.st_ino))
        except FileNotFoundError:continue
    return result

def candidates(root,now,active):
    for cam in root.iterdir():
        if not CAM.fullmatch(cam.name) or cam.is_symlink() or not cam.is_dir():continue
        for day in cam.iterdir():
            if not DAY.fullmatch(day.name) or day.is_symlink() or not day.is_dir():continue
            for f in day.iterdir():
                if not FILE.fullmatch(f.name) or f.is_symlink():continue
                try:s=f.stat(follow_symlinks=False)
                except FileNotFoundError:continue
                k=(s.st_dev,s.st_ino)
                if not stat.S_ISREG(s.st_mode) or k in active or now-s.st_mtime<10:continue
                yield (s.st_mtime,s.st_size,cam.name,day.name,f.name,k)

def unlink_safe(root,item,pid):
    _,_,cam,day,name,key=item
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open(root,flags)
    try:
        c=os.open(cam,flags,dir_fd=fd)
        try:
            d=os.open(day,flags,dir_fd=c)
            try:
                s=os.stat(name,dir_fd=d,follow_symlinks=False)
                if (s.st_dev,s.st_ino)!=key or not stat.S_ISREG(s.st_mode) or key in open_files(pid):return False
                os.unlink(name,dir_fd=d);return True
            finally:os.close(d)
        finally:os.close(c)
    finally:os.close(fd)

def recording_roots(name):
    base=state.directory(name,'video')
    yield base
    try: nested=state.directory(name,'video','ingest')
    except state.Error:return
    if nested.is_dir():yield nested


def all_candidates(name,now,active):
    for root in recording_roots(name):
        if root.is_dir():
            for row in candidates(root,now,active):
                yield row[0],root,row


def oldest(name,pid):
    root=state.directory(name,'video')
    if not root.is_dir() or shutil.disk_usage(root).free>=RESERVE:return None
    first=min(all_candidates(name,time.time(),open_files(pid)),default=None)
    return first[0] if first else None

def sweep(name,pid,limit=200):
    # Do not create folders and do not operate on a volume whose marker is lost.
    root=state.directory(name,'video')
    if not root.is_dir():return 0
    if shutil.disk_usage(root).free>=RESERVE:return 0
    active=open_files(pid);removed=0
    for _,folder,item in heapq.nsmallest(limit,all_candidates(name,time.time(),active)):
        if removed>=limit or shutil.disk_usage(root).free>=TARGET:break
        # Recheck disk identity before each removal.
        if folder not in set(recording_roots(name)):continue
        try:
            if unlink_safe(folder,item,pid):removed+=1
        except FileNotFoundError:continue
    if removed:diagnostics.log('storage','cyclic_overwrite',f'{name} · removed {removed} oldest completed segments')
    return removed
