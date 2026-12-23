"""One local LiteRT interpreter shared by all enabled substreams."""
import datetime
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time
import secrets
import sqlite3
import credentials as db
from . import state,diagnostics,identities,coral,trajectory,motion_roi
from .transport import local_url
from .video_decode import vaapi_args,frame_format,frame_bytes,motion_grid,rgb_bytes
from .signal_health import TamperGate
from .detection_schedule import MotionGate, model_labels, enrichment_labels, motion_regions, motion_mask, motion_delta

MODELS=Path(__file__).resolve().parent/'models'
SIZE=300*300*3


class Detector:
    def __init__(self,engine):
        import numpy as np
        try:from ai_edge_litert.interpreter import Interpreter,load_delegate
        except ImportError:from tflite_runtime.interpreter import Interpreter,load_delegate
        self.np=np
        delegates=[]
        suffix=''
        if engine!='cpu':
            device={'coral-usb':'usb','coral-pci':'pci'}[engine]
            delegates=[load_delegate(coral.delegate_library(),{'device':device})]
            suffix='_edgetpu'
        model=MODELS/('ssd_mobilenet_v2_coco_quant_postprocess'+suffix+'.tflite')
        self.labels=(MODELS/'coco_labels.txt').read_text().splitlines()
        self.core=Interpreter(model_path=str(model),num_threads=2,experimental_delegates=delegates)
        self.core.allocate_tensors()
        self.input=self.core.get_input_details()[0]['index']
        self.outputs=[v['index'] for v in self.core.get_output_details()]

    def warmup(self):
        data=self.np.zeros((1,300,300,3),dtype=self.np.uint8)
        self.core.set_tensor(self.input,data)
        self.core.invoke()

    def infer(self,buffer,labels,threshold):
        data=self.np.frombuffer(buffer,dtype=self.np.uint8).reshape(1,300,300,3)
        self.core.set_tensor(self.input,data)
        self.core.invoke()
        boxes,classes,scores,count=(self.core.get_tensor(k)[0] for k in self.outputs)
        found=[]
        for i in range(int(count)):
            n=int(classes[i])
            if not 0<=n<len(self.labels):continue
            species=self.labels[n]
            name="pet" if species in identities.ANIMALS else species
            score=round(float(scores[i])*100)
            if name in labels and score>=threshold:
                found.append(dict(label=name,score=score,box=[round(float(v),4) for v in boxes[i]]))
                if name=="pet":found[-1].update(species=species,description=species)
        return found


def overlap(a,b):
    y=max(0,min(a[2],b[2])-max(a[0],b[0]))
    x=max(0,min(a[3],b[3])-max(a[1],b[1]))
    inter=x*y
    area=lambda r:max(0,r[2]-r[0])*max(0,r[3]-r[1])
    return inter/max(1e-9,area(a)+area(b)-inter)

class ObjectTracker:
    """Associate individual detections across frames, tolerating brief misses."""
    def __init__(self):
        self.tracks={}
        self.observed={}
        self.serial=0
    def update(self,cam,objects,now,frame=None,require_vehicle_motion=False):
        tracks=self.tracks.setdefault(cam,{})
        for k,t in list(tracks.items()):
            if now-t['seen']>30:
                if frame is not None and t.get('patch') is not None:
                    patch=self.patch(frame,t['box'])
                    if patch is not None and self.similar(patch,t['patch']):
                        t['changed']=0
                        continue
                    t['changed']=t.get('changed',0)+1
                    if t['changed']<5:continue
                del tracks[k]
        used=set();new=[];observed=[]
        for e in sorted(objects,key=lambda e:e['score'],reverse=True):
            patch=self.patch(frame,e['box']) if frame is not None else None
            candidates=[]
            for k,t in tracks.items():
                if k in used or t['label']!=e['label'] or t.get('species')!=e.get('species'):
                    continue
                if now-t['seen']>30 and patch is not None and t.get('patch') is not None:
                    # Compare the SAME image coordinates, not two independently
                    # resized detection boxes. Detector jitter must not turn an
                    # unchanged parked object into a new event after a long gap.
                    # A genuine appearance change at the old position still fails.
                    if e['label'] in ('car','truck','bus','motorcycle','bicycle'):
                        fixed=self.patch(frame,t['box'])
                        if fixed is None or not self.similar(t['patch'],fixed) or overlap(e['box'],t['box'])<.5:
                            continue
                    elif not self.similar(t['patch'],patch):
                        continue
                score=overlap(e['box'],t['box'])
                if require_vehicle_motion and e['label'] in motion_roi.VEHICLES and score<.25:
                    score=max(score,motion_roi.follow_score(t,e,now))
                candidates.append((score,k))
            score,k=max(candidates,default=(0,None))
            if score<.25:
                self.serial+=1;k=self.serial
            previous_track=tracks.get(k,{})
            previous_binding=previous_track.get('trajectory')
            clean={key:value for key,value in e.items() if not key.startswith('_')}
            emitted=previous_track.get('event_emitted',False)
            anchor=previous_track.get('stationary_anchor',clean['box'])
            gated=require_vehicle_motion and e['label'] in motion_roi.VEHICLES
            if not gated:confirmed=True
            elif not previous_track:
                confirmed=bool(e.get('_motion_verified'))
            else:
                # A detected parked car can receive motion evidence from a
                # passing vehicle or headlight reflection. It only becomes
                # a new event if its own geometry leaves the stationary anchor.
                confirmed=bool(e.get('_local_motion') and motion_roi.movement({'box':anchor},e))
            if confirmed and not emitted:
                new.append(dict(clean,track_id=k));emitted=True
            motion_seen=bool(e.get('_motion_verified') and (confirmed or emitted))
            vx=previous_track.get('vx',0.)
            if motion_seen and previous_track.get('motion_seen') and now>previous_track['seen']:
                oldx=motion_roi.center(previous_track['box'])[1];newx=motion_roi.center(clean['box'])[1]
                vx=(newx-oldx)/(now-previous_track['seen'])
            tracks[k]=dict(clean,seen=now,patch=patch,changed=0,event_emitted=emitted,
                           stationary_anchor=anchor,motion_seen=motion_seen,vx=vx)
            if previous_binding is not None:tracks[k]['trajectory']=previous_binding
            observed.append(dict(clean,track_id=k))
            used.add(k)
        self.observed[cam]=observed
        return new
    @staticmethod
    def patch(frame,box):
        h,w=frame.shape[:2]
        y,x,Y,X=[max(0,min(size,round(v*size))) for v,size in zip(box,(h,w,h,w))]
        if Y-y<5 or X-x<5:return None
        import numpy as np
        return frame[np.linspace(y,Y-1,16).astype(int)[:,None],np.linspace(x,X-1,16).astype(int)[None,:]].astype(np.float32)
    @staticmethod
    def similar(a,b):
        import numpy as np
        delta=a-b
        delta-=np.median(delta,axis=(0,1))
        return float(np.mean(np.abs(delta)))<18


def log_event(volume,cam,event,now):
    if cam in state.policy()['paused']:return False
    diagnostics.log(cam,'motion_detected' if event['label']=='motion' else 'ai_detection',event['label']+' · '+str(event['score'])+'%')
    day=time.strftime('%Y%m%d',time.gmtime(now))
    folder=state.directory(volume,'events',cam,create=True)
    line=json.dumps(dict(event,at=round(now,3),camera=cam),separators=(',',':'))+'\n'
    with os.fdopen(os.open(folder/(day+'.jsonl'),os.O_CREAT|os.O_APPEND|os.O_WRONLY|os.O_NOFOLLOW,0o600),'a') as f:
        f.write(line)
    return True


def motion_score(np,buffer,previous,sensitivity,included=None,fmt="rgb24",width=300,height=300):
    # Sample a small grayscale grid; remove uniform exposure changes before thresholding.
    frame=motion_grid(np,buffer,fmt,width,height)
    if previous is None:return frame,0
    changed=motion_delta(np,frame,previous,sensitivity,included)
    # Scale against the full image so a tiny unmasked region cannot dominate.
    return frame,round(float(np.mean(changed))*100)


def run():
    from . import semantic,deferred,alarm_rules
    semantic.start(log_event)
    cfg=state.policy()
    import numpy as np
    import cv2
    cv2.setNumThreads(1)
    fmt=frame_format();width,height=640,360;size=frame_bytes(fmt,width,height)
    roi_budget=motion_roi.Budget()
    channels=state.worker_channels(cfg)
    detect=(set(cfg['detect'])|{c for c in cfg['record'] if state.mode(cfg,c)=='ai'})-set(cfg['paused'])
    motion={c for c in cfg['record'] if state.mode(cfg,c)=='motion' and c not in cfg['paused']}
    visible=set(cfg['labels'])-{'face','license_plate'}
    labels=model_labels(cfg['labels'])
    gates={c:MotionGate(cfg['event_hold']) for c in detect}
    tamper={c:TamperGate() for c in channels}
    masks={c:motion_mask(np,values) for c,values in cfg['motion_masks'].items() if values}
    stats={'motion_frames':0,'idle_refreshes':0,'inferences':0,'inferences_skipped':0,'roi_inferences':0,'vehicle_observations':0,'vehicle_events':0}
    model,engine,engine_note=coral.select(cfg['engine'],Detector) if detect and labels else (None,'cpu','')
    pipes={};last={};recent={};next_try={};last_report=0
    gpu=vaapi_args();cpu_until={};using_gpu=set();received=set()
    previous={};references={};triggers={};boxes={};motion_counts={};tracker=ObjectTracker()
    alarm_runtime=alarm_rules.Runtime()
    track_maintenance=trajectory.Maintenance()
    def event(cam,e,now):
        key=(cam,e['label'])
        if e['label']!='motion' or now-last.get(key,0)>=15:
            try:
                volume=state.event_volume(cfg)
                if log_event(volume,cam,e,now):return volume
            except (OSError,state.Error):
                diagnostics.log(cam,'event_storage_unavailable','','warning')
            finally:last[key]=now
        return None

    def observe(cam,now):
        target=triggers.setdefault(cam,{})
        target['ai']=max(now,target.get('ai',0))

    kinds=set(cfg['labels'])&{'face','license_plate'} if detect else set()
    with selectors.DefaultSelector() as sel:
        def drop(cam):
            proc,_,_=pipes.pop(cam)
            sel.unregister(proc.stdout)
            proc.stdout.close()
            if proc.poll() is None:proc.kill()
            proc.wait()
            next_try[cam]=time.time()+5
            if cam in using_gpu and cam not in received:
                # Render node access does not guarantee codec/driver support.
                cpu_until[cam]=time.monotonic()+300
                next_try[cam]=time.time()
                diagnostics.log(cam,'ai_decode_cpu_fallback','VAAPI did not produce frames','warning')
            using_gpu.discard(cam);received.discard(cam)
            previous.pop(cam,None);references.pop(cam,None);motion_counts.pop(cam,None);boxes.pop(cam,None)
            tracker.observed.pop(cam,None);alarm_runtime.reset_camera(cam)
            if cam in gates:gates[cam]=MotionGate(cfg['event_hold'])

        try:
            while True:
                now=time.time()
                for cam in channels:
                    if cam in pipes:
                        if now-pipes[cam][2]>30:drop(cam)
                    elif now>=next_try.get(cam,0):
                        hw=gpu if time.monotonic()>=cpu_until.get(cam,0) else []
                        if hw:using_gpu.add(cam)
                        cmd=['ffmpeg','-nostdin','-loglevel','error','-rtsp_transport','tcp',
                             '-threads','1',*hw,'-i',local_url(cam+'_sub'),'-an','-filter_threads','1',
                             '-vf','fps=1,scale=640:360','-pix_fmt',fmt,'-f','rawvideo','pipe:1']
                        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                        pipes[cam]=[p,bytearray(),now]
                        sel.register(p.stdout,selectors.EVENT_READ,cam)
                for key,_ in sel.select(.5):
                    cam=key.data
                    proc,buf,_=pipes[cam]
                    data=os.read(proc.stdout.fileno(),size-len(buf))
                    if not data:
                        drop(cam)
                        continue
                    buf.extend(data)
                    if len(buf)==size:
                        now=time.time()
                        pipes[cam][2]=recent[cam]=now
                        received.add(cam)
                        before=previous.get(cam)
                        sensitivity=state.motion_sensitivity_for(cfg,cam)
                        previous[cam],score=motion_score(np,buf,before,sensitivity,masks.get(cam),fmt,width,height)
                        change=tamper[cam].update(np,previous[cam],time.monotonic())
                        if change:
                            diagnostics.log(cam,change,'Possible lens occlusion or sudden darkness' if change=='lens_obstructed' else 'Normal image texture restored','warning' if change=='lens_obstructed' else 'info')
                        if cam in motion:
                            if score>=max(1,round(12-sensitivity*.11)):
                                motion_counts[cam]=motion_counts.get(cam,0)+1
                                if motion_counts[cam]>=2:
                                    triggers.setdefault(cam,{})['motion']=now
                                    event(cam,dict(label='motion',score=score),now)
                            else:motion_counts[cam]=0
                        if cam in detect and model:
                            moving=motion_regions(np,previous[cam],before,sensitivity,masks.get(cam))
                            due,active=gates[cam].step(time.monotonic(),moving)
                            if not due and alarm_runtime.needs_refresh(cam,now):
                                due=True;gates[cam].last=time.monotonic()
                                stats['alarm_refreshes']=stats.get('alarm_refreshes',0)+1
                            if moving:stats['motion_frames']+=1
                            if not due:
                                stats['inferences_skipped']+=1
                                buf.clear()
                                continue
                            stats['inferences']+=1
                            if not active:stats['idle_refreshes']+=1
                            frame=np.frombuffer(rgb_bytes(np,buf,fmt,width,height),dtype=np.uint8).reshape(height,width,3)
                            if cam not in references or not moving:references[cam]=frame.copy()
                            changed,regions=motion_roi.components(np,previous[cam],before,sensitivity,masks.get(cam))
                            roi=motion_roi.choose_roi(regions,width,height) if moving else None
                            roi_labels=[label for label in labels if label in motion_roi.VEHICLES or label=='pet']
                            selected_roi=roi if roi is not None and roi_labels and roi_budget.allow(cam,time.monotonic()) else None
                            def infer_scene(detector):
                                if selected_roi is not None:stats['roi_inferences']+=1
                                return motion_roi.detect_frame(np,detector,frame,changed,labels,cfg['threshold'],selected_roi,references.get(cam))
                            try:found=infer_scene(model)
                            except (OSError,RuntimeError):
                                if cfg['engine']!='auto' or engine=='cpu':raise
                                previous_engine=engine
                                model,engine=Detector('cpu'),'cpu'
                                engine_note='Fallback to CPU: '+previous_engine+' became unavailable'
                                diagnostics.log(cam,'ai_backend_fallback',engine_note,'warning')
                                found=infer_scene(model)
                            stats['vehicle_observations']+=sum(e['label'] in motion_roi.VEHICLES for e in found)
                            shown=[{k:v for k,v in e.items() if not k.startswith('_')} for e in found if e['label'] in visible]
                            boxes[cam]=dict(at=now,objects=shown)
                            # Archive-only enrichment cannot arm recording retrospectively.
                            if shown or (state.mode(cfg,cam)=='ai' and enrichment_labels(kinds,found)):
                                observe(cam,now)
                            tracked=tracker.update(cam,found,now,frame,require_vehicle_motion=True)
                            stats['vehicle_events']+=sum(e['label'] in motion_roi.VEHICLES for e in tracked)
                            new=[e for e in tracked if e['label'] in visible]
                            for e in tracked:
                                eligible=bool(enrichment_labels(kinds,[e])) and deferred.accepts(cfg,cam,now)
                                if eligible or e['label'] in visible:e['event_id']=secrets.token_hex(16)
                                volume=event(cam,e,now) if e['label'] in visible else None
                                if volume is not None:
                                    trajectory.bind(tracker.tracks[cam][e['track_id']],volume,e['event_id'],now)
                                if eligible:
                                    try:
                                        # Hidden helper classes get a job but never a visible base event.
                                        if volume is None and e['label'] not in visible:
                                            volume=state.event_volume(cfg)
                                        if volume and not deferred.submit(cfg,cam,volume,e,now):
                                            stats['enrichment_dropped']=stats.get('enrichment_dropped',0)+1
                                    except (OSError,sqlite3.Error,state.Error):
                                        stats['enrichment_dropped']=stats.get('enrichment_dropped',0)+1
                            trajectory.capture(cam,tracker.tracks[cam],now,visible,cfg)
                            alarms=alarm_runtime.observe(cam,tracker.observed.get(cam,[]),now)
                            if alarms:stats['rule_alarms']=stats.get('rule_alarms',0)+len(alarms)
                            if new:
                                try:semantic.submit(cam,state.event_volume(cfg),now)
                                except (OSError,state.Error):pass
                        buf.clear()
                track_maintenance.tick(cfg,now)
                if now-last_report>=3:
                    db.save('eagle-ai-status.json',dict(at=now,engine=engine,requested_engine=cfg['engine'],engine_note=engine_note,
                        active=sorted(c for c,t in recent.items() if now-t<10),triggers=triggers,boxes=boxes,alarm_error=alarm_runtime.error,tamper={c:'suspected' for c,t in tamper.items() if t.alarm},pipeline={**stats,'frame_format':fmt},decode={c:('vaapi' if c in using_gpu else 'cpu') for c in received}))
                    last_report=now
        finally:
            received.update(pipes)  # Normal shutdown is not a device failure.
            for cam in list(pipes):drop(cam)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:exit(0))
    signal.signal(signal.SIGINT,lambda *_:exit(0))
    try:run()
    except Exception:
        db.save('eagle-ai-status.json',dict(at=time.time(),active=[],error=True))
        raise SystemExit(1)
