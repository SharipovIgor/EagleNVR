import contextlib
import fcntl
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import credentials as db
from . import media,state,diagnostics,retention,coral,deferred,sftp_service,storage_monitor
from .transport import unified_enabled


def run():
    os.umask(0o077)
    os.chdir(db.ROOT)
    state.load_env()
    gate=open('.eagle-runtime.lock','a')
    fcntl.flock(gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
    media_type=media.UnifiedMedia if unified_enabled() else media.Media
    server=media_type()
    exiting=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:exiting.set())
    child=None
    sftp=sftp_service.ArchiveSupervisor()
    storage_health=storage_monitor.StorageMonitor()
    archive_worker=None
    archive_restart=0
    archive_notices={}
    archive_notice_check=0
    archive_queue={}
    prev=None
    last_active=set()
    last_storage=None
    last_sweep=0
    next_coral_scan=0
    coral_signature=()
    attempt=0
    child_started=0
    reload_file=db.ROOT/'eagle-reload'
    rev=reload_file.stat().st_mtime_ns if reload_file.exists() else 0
    try:
        while not exiting.is_set():
            # Storage checks have their own bounded background worker.
            with contextlib.suppress(Exception):
                storage_health.tick()
            # Optional archive failures must not fail-close the media server.
            with contextlib.suppress(Exception):
                sftp.tick()
            try:
                if reload_file.exists() and reload_file.stat().st_mtime_ns!=rev:
                    rev=reload_file.stat().st_mtime_ns
                    server.close()
                    server=media_type()
                    prev=None
                    media.stop(archive_worker)
                    archive_worker=None
                    archive_restart=0
                cfg=state.policy()
                names=state.cameras()
                state.validate(cfg,names)
                ai={k:cfg[k] for k in ('detect','threshold','volume','labels','engine','record','recording_modes','storage_pool','motion_sensitivity','motion_sensitivity_by_camera','event_hold','motion_masks','paused')}
                if cfg['engine']=='auto' and state.worker_channels(cfg):
                    now_mono=time.monotonic()
                    if now_mono>=next_coral_scan:
                        next_coral_scan=now_mono+5
                        coral_signature=coral.devices()
                    ai['coral_devices']=coral_signature
                else:
                    coral_signature=();next_coral_scan=0
                if ai!=prev:
                    media.stop(child)
                    child=None
                    prev=ai
                    attempt=0
                    db.save('eagle-ai-status.json',{'at':0,'active':[]})
                signals=db.read('eagle-ai-status.json',{}) if child and child.poll() is None else {}
                active=state.active_channels(cfg,signals)
                if cfg['overwrite'] and cfg['record'] and not state.available_pool(cfg) and time.monotonic()-last_sweep>=15:
                    last_sweep=time.monotonic()
                    pid=server.private.p.pid if server.private.running() else None
                    candidates=[]
                    for disk in state.pool(cfg):
                        try:
                            oldest=retention.oldest(disk,pid)
                            if oldest is not None:candidates.append((oldest,disk))
                        except (OSError,state.Error):pass
                    for _,disk in sorted(candidates):
                        try:retention.sweep(disk,pid)
                        except (OSError,state.Error):continue
                        if state.available_pool(cfg):break
                report=server.tick(names,cfg,active)
                actual=set(report['armed'])
                for cam in actual-last_active:diagnostics.log(cam,'recording_started',state.mode(cfg,cam))
                for cam in last_active-actual:diagnostics.log(cam,'recording_stopped',state.mode(cfg,cam))
                last_active=actual
                if report['storage_error']!=last_storage:
                    if report['storage_error']:diagnostics.log('storage','recording_storage_error',report['storage_error'],'warning')
                    last_storage=report['storage_error']
                report['ai']='Off'
                report['detecting']=[]
                kinds=set(cfg['labels'])&{'face','license_plate'}
                report['recognition']={}
                report['enrichment_queue']={}
                if kinds and set(state.worker_channels(cfg)).intersection(cfg['record']):
                    if time.monotonic()>=archive_notice_check:
                        archive_notice_check=time.monotonic()+3
                        deferred.apply_notices(cfg['record'],archive_notices,time.time())
                        try:archive_queue=deferred.queue_stats(time.time())
                        except (OSError,sqlite3.Error,state.Error):archive_queue={}
                    if (archive_worker is None or archive_worker.poll() is not None) and time.monotonic()>=archive_restart:
                        archive_restart=time.monotonic()+6
                        # A busy index must not interrupt recording or restart MediaMTX.
                        try:pending=deferred.has_due(time.time())
                        except (OSError,sqlite3.Error,state.Error):pending=False
                        if pending:
                            exe=db.ROOT/'.ai-venv/bin/python3'
                            try:
                                archive_worker=subprocess.Popen([str(exe) if exe.exists() else sys.executable,'-m','eagle.deferred'],
                                                                cwd=db.ROOT,start_new_session=True)
                            except OSError:
                                diagnostics.log('ai','archive_worker_start_failed','','warning')
                    archive=db.read('eagle-enrichment-status.json',{})
                    if archive_worker and archive_worker.poll() is None and 0<=time.time()-archive.get('at',0)<60:
                        report['recognition']=archive.get('recognition',{})
                        report['enrichment_queue']=archive.get('queue',{})
                    else:
                        report['enrichment_queue']=archive_queue
                        report['recognition']={k:('Waiting for recording segment' if archive_queue.get('pending') else 'Waiting for recorded events') for k in kinds}
                else:
                    media.stop(archive_worker)
                    archive_worker=None
                    archive_restart=0
                    report['recognition']={k:'Recording required' for k in kinds} if cfg['detect'] else {}
                report['tamper_alerts']={}
                report['ai_pipeline']={}
                report['ai_decode']={}
                report['ai_engine_note']=''
                if state.worker_channels(cfg):
                    if child and child.poll() is None and time.monotonic()-child_started>45:
                        heartbeat=db.read('eagle-ai-status.json',{}).get('at',0)
                        if not isinstance(heartbeat,(int,float)) or not 0<=time.time()-heartbeat<30:
                            diagnostics.log('ai','watchdog_restart','AI heartbeat expired','warning')
                            media.stop(child)
                            child=None
                    if not child or child.poll() is not None:
                        if time.monotonic()>attempt:
                            attempt=time.monotonic()+20
                            exe=db.ROOT/'.ai-venv/bin/python3'
                            child=subprocess.Popen([str(exe) if exe.exists() else sys.executable,'-m','eagle.ai'],
                                                    cwd=db.ROOT,start_new_session=True)
                            child_started=time.monotonic()
                    ai_status=db.read('eagle-ai-status.json',{})
                    if child and child.poll() is None:
                        if time.time()-ai_status.get('at',0)<10:report['detecting']=ai_status.get('active',[])
                        report['ai']=ai_status.get('engine',cfg['engine']) if report['detecting'] else 'Starting / waiting for substream'
                        report['ai_engine_note']=ai_status.get('engine_note','')
                        if time.time()-ai_status.get('at',0)<10:
                            report['ai_pipeline']=ai_status.get('pipeline',{})
                            report['ai_decode']=ai_status.get('decode',{})
                            report['tamper_alerts']=ai_status.get('tamper',{})
                    else:report['ai']='AI offline · check runtime, device and volume'
                db.save('eagle-status.json',{**report,'at':time.time()})
            except Exception:
                server.fail_closed()
                db.save('eagle-status.json',dict(at=time.time(),public=False,problem='Check media settings and gateway.log'))
            exiting.wait(1)
    finally:
        storage_health.close()
        with contextlib.suppress(Exception):
            sftp.close()
        media.stop(archive_worker)
        media.stop(child)
        server.close()
        db.save('eagle-status.json',{'at':0})


def container():
    procs=[]
    done=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:done.set())
    try:
        for script,args in [('eaglectl.py',['run']),('web.py',[])]:
            procs.append(subprocess.Popen([sys.executable,'-u',script,*args],cwd=db.ROOT))
        while not done.wait(.5):
            if any(p.poll() is not None for p in procs):raise SystemExit(1)
    finally:
        for p in procs:
            if p.poll() is None:p.terminate()
        for p in procs:p.wait()
