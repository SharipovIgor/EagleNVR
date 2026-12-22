"""Explicit opt-in SFTP archive configuration, completion hook and worker.

Use configure() only from the authenticated administrator API. The worker
does not transfer anything unless valid settings explicitly enable it.
"""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time

import credentials as db
from . import data_store, state
from .sftp_archive import ArchiveError, ArchiveQueue, ArchiveTarget, OpenSSHTransport, QueueLimits

CONFIG = "eagle-sftp-archive.json"
DEFAULT = dict(enabled=False, host="", port=22, user="", remote_directory="",
               identity_file="", known_hosts_file="", bandwidth_kbps=4096, cameras=[])
MAX_QUEUES = 16
MAX_CAMERAS = 128
LIMITS = QueueLimits(max_jobs=256, max_bytes=5*1024**3, history=100)
QUEUE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}-[a-f0-9]{24}\.sqlite\Z")
RECORDING = re.compile(r"(?:ingest/)?(cam[1-9][0-9]{0,5})_main/[0-9]{8}/[0-9]{10}-[0-9]{6}\.mp4\Z")


def _validate(row):
    if not isinstance(row, dict) or set(row)-set(DEFAULT):
        raise state.Error("Invalid SFTP archive settings.")
    row = {**DEFAULT, **row}
    if type(row["enabled"]) is not bool:
        raise state.Error("Choose whether SFTP archive is enabled.")
    for k in ("host", "user", "remote_directory", "identity_file", "known_hosts_file"):
        if not isinstance(row[k], str) or len(row[k]) > 512 or any(ord(ch)<32 or ord(ch)==127 for ch in row[k]):
            raise state.Error("Invalid SFTP archive field.")
    if type(row["port"]) is not int or not 1 <= row["port"] <= 65535:
        raise state.Error("Choose an SFTP port from 1 to 65535.")
    if type(row["bandwidth_kbps"]) is not int or not 128 <= row["bandwidth_kbps"] <= 65536:
        raise state.Error("Choose a bandwidth limit from 128 to 65536 kbps.")
    cameras = row["cameras"]
    if (not isinstance(cameras, list) or len(cameras)>MAX_CAMERAS
            or any(not isinstance(c,str) or not state.CHANNEL.fullmatch(c) for c in cameras)
            or len(set(cameras)) != len(cameras)):
        raise state.Error("Select valid archive cameras.")
    row["cameras"] = sorted(cameras)
    return row


def settings():
    file = db.ROOT/CONFIG
    try:
        fd = os.open(file, os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    except FileNotFoundError:
        return _validate({})
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode)&0o077 or info.st_size>32768):
            raise state.Error("SFTP archive settings must be a private file.")
        with os.fdopen(fd,"rb", closefd=False) as src:
            try:
                return _validate(json.loads(src.read(32769)))
            except (UnicodeError, ValueError) as exc:
                raise state.Error("Invalid SFTP archive settings.") from exc
    finally:
        os.close(fd)


def _target(row):
    target = ArchiveTarget(
        host=row["host"], user=row["user"], port=row["port"],
        remote_directory=row["remote_directory"],
        identity_file=row["identity_file"], known_hosts_file=row["known_hosts_file"],
        bandwidth_kbps=row["bandwidth_kbps"],
    )
    try:
        target.validate()
    except ArchiveError as exc:
        raise state.Error("SFTP archive: "+str(exc).replace("_"," ")+".") from None
    return target


def _state_root():
    if not data_store.config():
        raise state.Error("Configure a local SQLite state volume before enabling SFTP archive.")
    return data_store.directory()


def configure(data):
    if not isinstance(data,dict) or set(data)-set(DEFAULT):
        raise state.Error("Invalid SFTP archive fields.")
    try:
        existing=settings()
    except (OSError,state.Error):
        # An explicitly requested disable must always be possible even after
        # a corrupt local configuration. Other changes must repair it first.
        if data.get("enabled") is not False:
            raise
        existing=DEFAULT
    row = _validate({**existing, **data})
    if row["enabled"]:
        if not row["cameras"] or not set(row["cameras"]).issubset(state.cameras()):
            raise state.Error("Select existing cameras for SFTP archive.")
        _target(row)
        with data_store.lock():
            _state_root()
    # Atomic 0600 file, no secret key content or password.
    state.atomic(db.ROOT/CONFIG, json.dumps(row,sort_keys=True).encode())
    return row


def _queue_dir(create=False):
    root = _state_root()
    folder = root/"sftp-archive"
    if create:
        folder.mkdir(mode=0o700, exist_ok=True)
    if folder.exists() or folder.is_symlink():
        info = folder.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)&0o077:
            raise state.Error("Invalid archive queue directory.")
    return folder


def _volume_target(target, volume):
    # The volume namespace avoids collisions if identical segment timestamps
    # occur on different disks. Changing destination leaves old jobs in place.
    return dataclasses.replace(target, remote_directory=target.remote_directory+"/"+volume)


def _queue_path(folder, target, volume):
    if not state.VOLUME.fullmatch(volume):
        raise state.Error("Invalid archive volume.")
    return folder/f"{volume}-{target.binding[:24]}.sqlite"


@contextlib.contextmanager
def _creation_lock(folder):
    fd = os.open(folder/".create.lock", os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)&0o077:
            raise state.Error("Invalid archive creation lock.")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _queue(volume, target, create=False, transport=None):
    root = state.directory(volume,"video")
    if not root.is_dir():
        raise state.Error("Recording volume is unavailable.")
    folder = _queue_dir(create)
    target = _volume_target(target,volume)
    path = _queue_path(folder,target,volume)
    if not path.exists():
        if not create:
            return None
        with _creation_lock(folder):
            if not path.exists():
                if sum(1 for p in folder.iterdir() if QUEUE_FILE.fullmatch(p.name))>=MAX_QUEUES:
                    raise ArchiveError("queue_capacity")
                return ArchiveQueue(root,path,target,limits=LIMITS,transport=transport)
    return ArchiveQueue(root,path,target,limits=LIMITS,transport=transport)


def _notice_result(camera, result):
    if result in ("full","busy","queue_capacity","unavailable"):
        # Overwrite one bounded local error marker, never emit remote syslog
        # or block recording by enlarging the diagnostics journal.
        try:
            folder = _queue_dir(False)
            if folder.is_dir():
                state.atomic(folder/".last_enqueue_error",json.dumps({"camera":camera,"error":result,"at":time.time()}).encode())
        except (OSError,state.Error):
            pass
    return result


def on_segment_complete(camera, segment):
    """Return disabled/skipped/queued/...; never perform a network transfer."""
    try:
        row=settings()
        if not row["enabled"]:
            return "disabled"
        if camera not in row["cameras"] or not state.CHANNEL.fullmatch(camera):
            return "skipped"
        p=Path(segment)
        if not p.is_absolute():
            return "invalid_segment"
        target=_target(row)
        # Use only the marker-verified configured recording pool; search no files.
        with data_store.lock():
            for volume in state.pool(state.policy()):
                try:
                    root=state.directory(volume,"video")
                    relative=p.relative_to(root).as_posix()
                except (OSError,ValueError,state.Error):
                    continue
                match=RECORDING.fullmatch(relative)
                if not match or match[1]!=camera:
                    return "invalid_segment"
                queue=_queue(volume,target,create=True)
                return _notice_result(camera,queue.enqueue(p,finalized=True))
        return _notice_result(camera,"unavailable")
    except ArchiveError as exc:
        return _notice_result(camera,"queue_capacity" if str(exc)=="queue_capacity" else "unavailable")
    except (OSError,state.Error,sqlite3.Error,ValueError):
        return _notice_result(camera,"unavailable")


def _registered_volumes():
    # A removed recording-pool member may still contain pending, finalized
    # segments. Only previously registered/marker-verified volumes are processed.
    table=db.read("volumes.json",{})
    return sorted(v for v in table if state.VOLUME.fullmatch(v))


def _active_queues(target, *, transport=None):
    folder=_queue_dir(False)
    if not folder.is_dir():
        return
    for volume in _registered_volumes():
        path=_queue_path(folder,_volume_target(target,volume),volume)
        if not path.is_file() or path.is_symlink():
            continue
        try:
            yield _queue(volume,target,transport=transport)
        except (OSError,state.Error,ArchiveError,sqlite3.Error):
            continue


def status():
    report=dict(enabled=False, valid=True, queued=0, queued_bytes=0, sent=0, failed=0,
                inactive_queues=0, unavailable_queues=0, last_error="", worker_active=False)
    try:
        row=settings()
        report["enabled"]=row["enabled"]
        if not row["enabled"]:
            return report
        target=_target(row)
        with data_store.lock():
            folder=_queue_dir(False)
            if not folder.is_dir():
                return report
            expected={_queue_path(folder,_volume_target(target,v),v):v for v in _registered_volumes()}
            # Read existing queues without creating new databases.
            for path in folder.iterdir():
                if not QUEUE_FILE.fullmatch(path.name):
                    continue
                if path not in expected:
                    report["inactive_queues"]+=1
                    continue
                try:
                    st=path.lstat()
                    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)&0o077:
                        raise state.Error("Invalid queue file.")
                    with contextlib.closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.1)) as con:
                        for kind,count,size in con.execute("select status,count(*),sum(size) from archive_jobs group by status"):
                            if kind in ("queued","sent","failed"):
                                report[kind]+=count
                                if kind=="queued":report["queued_bytes"]+=size
                        last=con.execute("select error,updated from archive_jobs where error<>'' order by updated desc,rowid desc limit 1").fetchone()
                        if last and last[1]>report.get("_error_at",0):
                            report["last_error"],report["_error_at"]=last
                except (OSError,state.Error,sqlite3.Error):
                    report["unavailable_queues"]+=1
            try:
                marker=folder/".last_enqueue_error"
                if marker.is_symlink() or marker.stat().st_size>1024:raise ValueError()
                err=json.loads(marker.read_text())
                if err["error"] in ("full","busy","queue_capacity","unavailable") and err["at"]>report.get("_error_at",0):
                    report["last_error"]=err["error"]
            except (OSError,ValueError,KeyError,TypeError):
                pass
            try:
                heartbeat=folder/".worker"
                report["worker_active"]=0<=time.time()-heartbeat.stat().st_mtime<45
            except OSError:
                pass
    except (OSError,state.Error,ArchiveError,sqlite3.Error,ValueError):
        report.update(valid=False,last_error="configuration_or_storage_unavailable")
    report.pop("_error_at",None)
    return report


class ArchiveSupervisor:
    """Nonblocking lifecycle hook for the existing recorder supervisor.

    No worker is started until the administrator explicitly enables a valid
    configured destination. The worker's lifetime flock also prevents a
    separately started maintenance unit from running a second uploader.
    """
    def __init__(self, *, clock=time.monotonic, popen=None, killpg=os.killpg):
        self.clock=clock
        self.popen=popen or subprocess.Popen
        self.killpg=killpg
        self.worker=None
        self.signature=None
        self.stopping=None
        self.next_check=0
        self.retry_at=0

    def _stop(self,now):
        if self.worker is not None and self.worker.poll() is None and self.stopping is None:
            self.stopping=now
            with contextlib.suppress(OSError):
                self.worker.terminate()

    def _reap(self,now):
        if self.worker is None:return
        if self.worker.poll() is not None:
            if self.stopping is None:self.retry_at=max(self.retry_at,now+30)
            self.worker=None
            self.stopping=None
        elif self.stopping is not None and now-self.stopping>=8:
            with contextlib.suppress(OSError):
                self.killpg(self.worker.pid,signal.SIGKILL)

    def tick(self):
        now=self.clock()
        self._reap(now)
        if now<self.next_check:return
        self.next_check=now+2
        try:
            row=settings()
        except (OSError,state.Error,ValueError):
            self._stop(now)
            self.signature=None
            self.retry_at=now+30
            return
        if row!=self.signature:
            self.signature=row
            self._stop(now)
            self.retry_at=0
        if not row["enabled"]:
            self._stop(now)
            return
        if self.worker is not None or now<self.retry_at:return
        try:
            _target(row)
            if not row["cameras"] or not set(row["cameras"]).intersection(state.cameras()):
                raise state.Error("No archive cameras available.")
            with data_store.lock():
                _state_root()
            self.worker=self.popen([sys.executable,"-u","-m","eagle.sftp_service"],
                                   cwd=db.ROOT,start_new_session=True)
        except (OSError,state.Error,ArchiveError,sqlite3.Error,ValueError):
            # Missing credentials, lost state volume, or failed launch: retry
            # infrequently without touching recording or other services.
            self.retry_at=now+30

    def close(self):
        if self.worker is None:return
        self._stop(self.clock())
        try:
            self.worker.wait(timeout=6)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                self.killpg(self.worker.pid,signal.SIGKILL)
            self.worker.wait()
        self.worker=None
        self.stopping=None


def run():
    # A single worker handles all volumes sequentially; the service cgroup
    # and cancellation callback also stop a running SSH child on disable/exit.
    stop=threading.Event()
    for s in (signal.SIGINT,signal.SIGTERM):
        signal.signal(s,lambda *_:stop.set())
    os.umask(0o077)
    worker_fd=os.open(db.ROOT/".eagle-sftp-worker.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        fcntl.flock(worker_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cursor=0
        while not stop.is_set():
            worked=False
            try:
                row=settings()
                if row["enabled"]:
                    target=_target(row)
                    with data_store.lock():
                        folder=_queue_dir(True)
                    def heartbeat():
                        try:
                            marker=folder/".worker"
                            if folder.is_dir() and (not marker.exists() or time.time()-marker.stat().st_mtime>=15):
                                state.atomic(marker,b"active")
                        except OSError:
                            pass
                    # Recheck explicit config each second during a transfer.
                    def cancelled():
                        if stop.is_set():return True
                        try:
                            changed=settings()!=row
                            if not changed:heartbeat()
                            return changed
                        except (OSError,state.Error):return True
                    transport=OpenSSHTransport(cancelled=cancelled)
                    with data_store.lock():
                        heartbeat()
                        queues=list(_active_queues(target,transport=transport))
                    if queues and not cancelled():
                        cursor%=len(queues)
                        for offset in range(len(queues)):
                            queue=queues[(cursor+offset)%len(queues)]
                            if cancelled():break
                            # No state-store migration while the queue is in use.
                            with data_store.lock():
                                if queue.database.parent!=_queue_dir(False):continue
                                result=queue.process_once(set(row["cameras"]))
                                heartbeat()
                            if result not in ("idle","busy"):
                                cursor=(cursor+offset+1)%len(queues)
                                worked=result in ("sent","failed")
                                break
            except (OSError,state.Error,ArchiveError,sqlite3.Error,ValueError):
                pass
            if not worked:stop.wait(5)
    finally:
        os.close(worker_fd)


if __name__=="__main__":
    run()

