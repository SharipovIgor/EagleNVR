"""Bounded, explicit archive range export; no work on normal Playback requests."""
from __future__ import annotations
import contextlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import tempfile
import threading
import time

from . import state, playback_cache

MAX_SECONDS = 3600
MAX_FILES = 60
MAX_BYTES = 1024 * 1024 * 1024
RESERVE_DISK = 256 * 1024 * 1024
_GATE = threading.Lock()
_RESULTS = {}
_RESULT_LOCK = threading.Lock()


def interval(camera, begin, end):
    try:
        start, stop = float(begin), float(end)
    except (TypeError, ValueError):
        raise state.Error('Select a valid time range.')
    if camera not in state.cameras() or not all(math.isfinite(v) for v in (start, stop)) or not 0 < start < stop < 5000000000 or not .1 <= stop-start <= MAX_SECONDS:
        raise state.Error('Select one camera and a range of up to one hour.')
    return start, stop


def probe(file):
    """Read video packets only for files explicitly selected for export."""
    fd = file.fileno()
    before = os.fstat(fd)
    try:
        r = subprocess.run(['nice','-n','10','ffprobe','-v','error','-select_streams','v:0',
                            '-read_intervals','%+#20001','-show_entries',
                            'packet=pts_time,duration_time,flags:stream=codec_name,width,height,has_b_frames:format=start_time,duration',
                            '-of','json','/proc/self/fd/'+str(fd)],
                           pass_fds=(fd,),capture_output=True,check=True,timeout=8)
        doc = json.loads(r.stdout)
        origin = float(doc.get('format', {}).get('start_time') or 0)
        stream = doc['streams'][0]
        packets = [(float(p['pts_time'])-origin, float(p.get('duration_time') or 0), 'K' in p.get('flags',''))
                   for p in doc.get('packets',[]) if p.get('pts_time') not in (None,'N/A')]
        if not packets or len(packets) >= 20000 or any(not math.isfinite(t) or not math.isfinite(d) or d < 0 for t,d,_ in packets):
            raise ValueError()
        first = max(0,min(t for t,_,_ in packets))
        last = max(t+d for t,d,_ in packets)
        # Do not silently treat a bounded packet scan as complete.
        duration=float(doc.get('format',{}).get('duration') or 0)
        if math.isfinite(duration) and duration>last+2:raise ValueError('Incomplete packet index')
        if last <= first or (before.st_size,before.st_mtime_ns)!=(os.fstat(fd).st_size,os.fstat(fd).st_mtime_ns):
            raise ValueError()
        return dict(first=first,last=last,keys=sorted(t for t,_,k in packets if k and t>=0),
                    signature=(stream['codec_name'],stream['width'],stream['height']),
                    fast=stream.get('has_b_frames',1)==0,origin=origin,points=[t for t,_,_ in packets])
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,IndexError,TypeError) as exc:
        raise state.Error('Cannot verify recording frame times.') from exc


def plan_parts(begin, end, rows):
    """Rows contain source start, verified video bounds and keyframe offsets."""
    parts=[];covered=begin
    rows=sorted(rows,key=lambda r:r['at'])
    for i,row in enumerate(rows):
        at=row['at'];p=row['probe']
        first=max(begin,covered,at+p['first'])
        next_at=next((n['at'] for n in rows[i+1:] if n['at']>at),end)
        last=min(end,at+p['last'],next_at)
        if last<=first:continue
        if parts and first<parts[-1]['end']:first=parts[-1]['end']
        keys=[at+k for k in p['keys'] if first-.0002<=at+k<last]
        fast_start=max(first,keys[0]) if keys else None
        parts.append(dict(row=row,start=first,end=last,fast_start=fast_start))
        covered=last
        if covered>=end:break
    if not parts:raise state.Error('No completed video in that time range.')
    covered_duration=sum(p['end']-p['start'] for p in parts)
    fast_available=all(p['fast_start'] is not None and p['row']['probe']['fast'] for p in parts) and len({p['row']['probe']['signature'] for p in parts})==1
    fast_loss=sum(p['fast_start']-p['start'] for p in parts) if fast_available else 0
    return parts,dict(begin=begin,end=end,actualBegin=parts[0]['start'],actualEnd=parts[-1]['end'],
                     gapSeconds=round(max(0,end-begin-covered_duration),3),fastAvailable=fast_available,
                     fastLoss=round(fast_loss,3),files=len(parts))


@contextlib.contextmanager
def selected(camera,begin,end,clips,file_for):
    begin,end=interval(camera,begin,end)
    candidates=[c for c in clips if c['at']<end and c['end']>begin-2]
    if not candidates:raise state.Error('No completed recording in the selected interval.')
    if len(candidates)>MAX_FILES:raise state.Error('Too many recording fragments; choose a shorter interval.')
    with contextlib.ExitStack() as stack:
        rows=[]
        for c in candidates:
            source=file_for(c)
            f=stack.enter_context(os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb'))
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size<1024 or time.time()-st.st_mtime<3:continue
            p=probe(f)
            rows.append(dict(at=c['at'],volume=c['volume'],file=f,size=st.st_size,probe=p))
        parts,summary=plan_parts(begin,end,rows)
        yield parts,summary


def run_ffmpeg(args,fds,cap,timeout):
    subprocess.run(['prlimit',f'--fsize={cap}:{cap}','--','nice','-n','15','ffmpeg','-nostdin','-v','error',*args],
                   pass_fds=tuple(fds),check=True,timeout=timeout,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)


def render(parts,mode,folder,cap):
    """Cut each source independently; join on the verified selected interval boundaries.
    Matroska intermediate audio is PCM; AAC is encoded only once in the final MP4.
    This avoids concat demuxer outpoint dropping video when audio packets lead.
    """
    manifest=folder/'input.ffconcat';out=folder/'export.mp4'
    lines=['ffconcat version 1.0'];pieces=[];used=0;total=0;expected_frames=0
    deadline=time.monotonic()+(1800 if mode=='exact' else 180)
    try:
        for i,p in enumerate(parts):
            row=p['row'];fd=row['file'].fileno()
            start=p['fast_start'] if mode=='fast' else p['start']
            duration=p['end']-start
            offset=start-row['at']  # ffmpeg input seek is relative to the source format start
            piece=folder/f'part-{i:03d}.mkv'
            source='/proc/self/fd/'+str(fd)
            if mode=='fast':
                # Output seeking discards earlier packets; the planned start is a keyframe.
                args=['-i',source,'-ss',f'{max(0,offset-.00015):.6f}','-t',f'{duration:.6f}',
                      '-map','0:v:0','-map','0:a:0?','-c:v','copy']
            else:
                args=['-ss',f'{offset:.6f}','-i',source,'-t',f'{duration:.6f}',
                      '-map','0:v:0','-map','0:a:0?','-fps_mode','passthrough','-enc_time_base:v','1:90000',
                      '-c:v','libx264','-preset','ultrafast','-crf','23','-threads:v','1','-filter_threads','1']
            remaining=deadline-time.monotonic()
            if cap-used<1024*1024 or remaining<=0:raise ValueError()
            run_ffmpeg(args+['-c:a','pcm_s16le','-f','matroska',str(piece)],[fd],cap-used,remaining)
            size=piece.stat().st_size
            if not size:raise ValueError()
            used+=size;pieces.append(piece);total+=duration
            expected_frames+=sum(1 for pts in row['probe']['points'] if offset-.0002<=pts<offset+duration-.0002)
            lines.extend([f'file {piece.name}',f'duration {duration:.6f}'])
        manifest.write_text('\n'.join(lines)+'\n')
        remaining=deadline-time.monotonic()
        if cap-used<1024*1024 or remaining<=0:raise ValueError()
        run_ffmpeg(['-f','concat','-safe','1','-i',str(manifest),'-t',f'{total:.6f}',
                    '-map','0:v:0','-map','0:a:0?','-c:v','copy','-c:a','aac','-b:a','48k','-threads:a','1',
                    '-movflags','+faststart','-f','mp4',str(out)],[],cap-used,remaining)
        # Fail closed rather than returning a silent, short or truncated video.
        doc=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
                                               'stream=codec_type,start_time,duration,nb_frames:format=duration',
                                               '-of','json',str(out)],timeout=6))
        video=next(v for v in doc['streams'] if v['codec_type']=='video')
        tolerance=max(.2,.12*len(parts))
        if abs(int(video['nb_frames'])-expected_frames)>max(2,len(parts)) or abs(float(doc['format']['duration'])-total)>tolerance:
            raise ValueError('Unexpected frame count or duration')
        if abs(float(video['duration'])-total)>tolerance:raise ValueError('Video duration mismatch')
        audio=next((v for v in doc['streams'] if v['codec_type']=='audio'),None)
        if audio and abs(float(audio['duration'])-total)>max(.3,.18*len(parts)):raise ValueError('Audio duration mismatch')
        return out
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,StopIteration) as exc:
        raise state.Error('Export could not be verified. Try a shorter interval or a precise export.') from exc
    finally:
        for piece in pieces:piece.unlink(missing_ok=True)


def cleanup(token):
    with _RESULT_LOCK:
        item=_RESULTS.pop(token,None)
    if item:item['temp'].cleanup()


def prepare(user,camera,begin,end,mode,clips,file_for,accepted_gap=0,accepted_loss=0):
    if mode not in ('fast','exact'):raise state.Error('Choose export mode.')
    if not _GATE.acquire(blocking=False):raise state.Error('Another export is running. Try again when it finishes.')
    temp=None
    try:
        with _RESULT_LOCK:
            if _RESULTS:raise state.Error('Download the previous export first or wait for it to expire.')
        with selected(camera,begin,end,clips,file_for) as (parts,summary):
            if mode=='fast' and not summary['fastAvailable']:raise state.Error('This interval requires precise export.')
            try:gap,loss=float(accepted_gap),float(accepted_loss)
            except (TypeError,ValueError):raise state.Error('Check the selected interval again.')
            if not math.isfinite(gap) or not math.isfinite(loss) or gap<0 or loss<0 or summary['gapSeconds']>gap+.2 or (mode=='fast' and summary['fastLoss']>loss+.15):
                raise state.Error('Recording coverage changed. Check the selected interval again.')
            estimate=sum(p['row']['size'] for p in parts)
            cap=min(MAX_BYTES,max(8*1024*1024,estimate*(6 if mode=='exact' else 3)+16*1024*1024))
            # Typical exports use RAM only. Larger exports stage only on registered recording storage.
            ram_limit=min(playback_cache.MAX_BYTES,playback_cache._available_memory()-playback_cache.RESERVE,
                          shutil.disk_usage('/dev/shm').free-8*1024*1024)
            if cap<=ram_limit and playback_cache._tmpfs_root(Path('/dev/shm/eagle-range-test')):
                parent=Path('/dev/shm')
            else:
                parent=None
                for v in dict.fromkeys(p['row']['volume'] for p in parts):
                    try:
                        d=state.directory(v,'exports',create=True)
                        if shutil.disk_usage(d).free>=cap+RESERVE_DISK:parent=d;break
                    except (OSError,state.Error):continue
                if parent is None:raise state.Error('Not enough free export storage.')
            temp=tempfile.TemporaryDirectory(prefix='eagle-cut-',dir=parent)
            output=render(parts,mode,Path(temp.name),cap)
            exported_begin=parts[0]['fast_start'] if mode=='fast' else parts[0]['start']
            exported_end=parts[-1]['end']
            filename=f'{camera}-{time.strftime("%Y%m%d-%H%M%S",time.localtime(exported_begin))}-{time.strftime("%H%M%S",time.localtime(exported_end))}.mp4'
            token=secrets.token_urlsafe(24)
            with _RESULT_LOCK:_RESULTS[token]=dict(user=user,temp=temp,output=output,filename=filename)
            temp=None
            timer=threading.Timer(300,cleanup,args=(token,));timer.daemon=True;timer.start()
            return {'token':token,'filename':filename,'exportBegin':exported_begin,'exportEnd':exported_end,**summary}
    finally:
        if temp:temp.cleanup()
        _GATE.release()


def download(h,token):
    with _RESULT_LOCK:
        item=_RESULTS.get(token)
        if not item or item['user']!=h.user:raise state.Error('Export expired or unavailable.')
        _RESULTS.pop(token)
    try:
        with item['output'].open('rb') as f:
            h.send_response(200);h.send_header('Content-Type','video/mp4')
            h.send_header('Content-Disposition',f'attachment; filename="{item["filename"]}"')
            h.send_header('Content-Length',str(os.fstat(f.fileno()).st_size))
            h.send_header('Cache-Control','no-store');h.end_headers()
            with contextlib.suppress(OSError):
                while chunk:=f.read(256*1024):h.wfile.write(chunk)
    finally:item['temp'].cleanup()
