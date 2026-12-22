"""Optional, stable local data volume for SQLite metadata and diagnostic logs.

Never create a second empty database when the configured volume is missing.
Network shares and filesystems without enforceable POSIX permissions are not
eligible for the SQLite store; the recording pool can still use them.
"""
import contextlib
import fcntl
import os
import json
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import tempfile
from functools import lru_cache
import credentials as db
from . import state

CONFIG='eagle-data-store.json'
NAMES=('diagnostics.sqlite','recognition-index.sqlite3')
LOCAL_FS=frozenset(('ext2','ext3','ext4','xfs','btrfs','zfs','f2fs'))
MARKER='.eagle-state-store'

@lru_cache(maxsize=16)
def filesystem_type(path,device):
    try:
        result=subprocess.check_output(['findmnt','-n','-T',path,'-o','FSTYPE'],text=True,timeout=3).strip()
    except (OSError,subprocess.SubprocessError) as e:raise state.Error('Cannot verify the local data filesystem.') from e
    return result

def config():
    row=db.read(CONFIG,{})
    if not row:return {}
    if (not isinstance(row,dict) or not state.VOLUME.fullmatch(str(row.get('volume','')))
            or not re.fullmatch('[a-f0-9]{32}',str(row.get('id','')))):
        raise state.Error('Invalid state-store configuration.')
    return row

def _check_folder(folder):
    info=folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
        raise state.Error('The state directory must be private (0700) and owned by the Eagle service user.')
    if not os.access(folder,os.W_OK):raise state.Error('The data store is read-only.')
    fs=filesystem_type(str(folder),info.st_dev)
    if fs not in LOCAL_FS:raise state.Error('SQLite data storage requires local ext4/XFS/Btrfs/ZFS (not '+fs+').')
    return fs

def directory():
    row=config()
    if not row:return db.ROOT
    folder=state.directory(row['volume'],'state')
    _check_folder(folder)
    marker=folder/MARKER
    if marker.is_symlink() or not marker.is_file() or marker.read_text().strip()!=row['id']:
        raise state.Error('Configured state disk is offline or does not match. No replacement database will be created.')
    return folder

def database_path(name):
    if name not in NAMES:raise state.Error('Unknown data file.')
    return directory()/name

@contextlib.contextmanager
def lock(exclusive=False):
    fd=os.open(db.ROOT/'.eagle-data-store.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB if exclusive else fcntl.LOCK_SH)
        yield
    finally:os.close(fd)

def status():
    try:
        row=config();folder=directory()
        return {'volume':row.get('volume',''),'location':str(folder),'available':True}
    except (OSError,state.Error) as exc:
        return {'available':False,'error':str(exc)}

def require_stopped():
    if os.getuid()==0:raise state.Error('Run as the Eagle service user, not root.')
    for unit in ('eagle-nvr.service','eagle-web.service'):
        try:
            status=subprocess.run(['systemctl','is-active','--quiet',unit],timeout=3).returncode
            if status==0:raise state.Error('Stop both Eagle services before moving database files.')
        except (OSError,subprocess.TimeoutExpired):
            pass
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or proc.name==str(os.getpid()):continue
        try:
            if (proc/'cwd').resolve()!=db.ROOT.resolve():continue
            argv=(proc/'cmdline').read_bytes().split(b'\0')
            names={Path(os.fsdecode(a)).name for a in argv if a}
            if names.intersection({'web.py','eagle.ai','eagle.deferred'}) or ('eaglectl.py' in names and b'run' in argv):
                raise state.Error('A recorder or web process is still running. Stop it before migration.')
        except (OSError,UnicodeError):pass

def configure(volume):
    """Offline-only migration. Copy with SQLite's backup API and verify before switch."""
    require_stopped()
    with lock(exclusive=True):
        current=config()
        if current.get('volume')==volume:return status()
        previous=directory()
        root=state.volume(volume,write=True)
        fs=filesystem_type(str(root),root.stat().st_dev)
        if fs not in LOCAL_FS:raise state.Error('SQLite data storage requires local ext4/XFS/Btrfs/ZFS (not '+fs+').')
        folder=state.directory(volume,'state',create=True);_check_folder(folder)
        marker=folder/MARKER
        if marker.exists() or marker.is_symlink() or any((folder/n).exists() or (folder/n).is_symlink() for n in NAMES):
            raise state.Error('Destination already contains a state store. Refusing to overwrite it.')
        created=[];temps=[]
        try:
            for name in NAMES:
                source=previous/name
                if source.is_symlink():raise state.Error('Invalid existing database path.')
                if not source.exists():continue
                if not source.is_file():raise state.Error('Invalid existing database.')
                fd,temp=tempfile.mkstemp(prefix='.migration-',dir=folder);os.close(fd);temp=Path(temp);temps.append(temp)
                with contextlib.closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=5)) as src, contextlib.closing(sqlite3.connect(temp,timeout=5)) as dest:
                    src.backup(dest)
                    if dest.execute('pragma quick_check').fetchone()[0]!='ok':raise state.Error('Copied database did not pass integrity check.')
                with temp.open('rb') as f:os.fsync(f.fileno())
                os.replace(temp,folder/name);created.append(folder/name)
            uid=secrets.token_hex(16)
            state.atomic(marker,uid.encode());created.append(marker)
            state.atomic(db.ROOT/CONFIG,json.dumps({'volume':volume,'id':uid}).encode())
        except BaseException:
            # The original database and config remain authoritative if copying fails.
            if config()==current:
                for p in created:p.unlink(missing_ok=True)
            raise
        finally:
            for p in temps:p.unlink(missing_ok=True)
        return status()
