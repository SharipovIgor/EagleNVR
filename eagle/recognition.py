"""Local recognition. Frames and enrolled face embeddings are never sent off-box."""
import argparse
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request
import math

import credentials as db
from . import state, model_catalog, identities
from .transport import local_url

FILES = {
 'face_detection_yunet_2023mar.onnx': ('face_detection_yunet', 232589, '8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4'),
 'face_recognition_sface_2021dec.onnx': ('face_recognition_sface', 38696353, '0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79'),
}
BASE = 'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/'
MODELS = model_catalog.ROOT
GALLERY = 'face-library.json'
PLATE = re.compile(r'(?=[A-Z0-9]*[0-9])[A-Z0-9]{4,8}')
MAX_PROFILES = 256


@functools.lru_cache(maxsize=16)
def _valid(path, size, sha, mtime_ns):
    return path.stat().st_size == size and hashlib.sha256(path.read_bytes()).hexdigest() == sha


def face_installed():
    try:
        return all(_valid(MODELS/name,size,sha,(MODELS/name).stat().st_mtime_ns)
                   for name, (_,size,sha) in FILES.items())
    except OSError:
        return False


def provision():
    MODELS.mkdir(exist_ok=True)
    if not face_installed():
        for name, (folder,size,sha) in FILES.items():
            with urllib.request.urlopen(BASE+folder+'/'+name,timeout=30) as r:
                content=r.read(size+1)
            if len(content)!=size or hashlib.sha256(content).hexdigest()!=sha:
                raise state.Error('Face model checksum mismatch: '+name)
            state.atomic(MODELS/name,content)
    if not model_catalog.installed():
        model_catalog.change(dict(id='plate-0106',action='install'))
    Faces()
    Plates()
    print('YuNet, SFace, plate detector and OCR loaded.')


def read_gallery():
    path=db.ROOT/GALLERY
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd,'r',encoding='utf-8') as f:
        import stat
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_size>2_000_000:
            raise state.Error('Face library must be a private file owned by the Eagle service user.')
        rows=json.load(f)
    if not isinstance(rows,dict) or len(rows)>MAX_PROFILES:raise state.Error('Invalid face library.')
    return rows


class Faces:
    def __init__(self):
        if not face_installed():raise state.Error('Face models not installed.')
        import cv2 as cv
        import numpy as np
        self.cv,self.np=cv,np
        cv.setNumThreads(2)
        self.det=cv.FaceDetectorYN.create(str(MODELS/next(iter(FILES))),'',(320,320),0.85,0.3,50)
        self.rec=cv.FaceRecognizerSF.create(str(MODELS/'face_recognition_sface_2021dec.onnx'),'')
        self.rev=None
        self.names=[]
        self.embeddings=np.empty((0,128),dtype=np.float32)

    def detections(self,frame):
        h,w=frame.shape[:2]
        self.det.setInputSize((w,h))
        _,rows=self.det.detect(frame)
        return [] if rows is None else rows[:8]

    def embedding(self,frame,row):
        v=self.rec.feature(self.rec.alignCrop(frame,row)).reshape(-1)
        return v/max(float(self.np.linalg.norm(v)),1e-8)

    def reload(self):
        path=db.ROOT/GALLERY
        try:st=path.lstat();rev=(st.st_mtime_ns,st.st_ino,st.st_mode)
        except FileNotFoundError: rev=()
        if self.rev==rev:return
        # Fail closed: a corrupted library must not leave stale identities active.
        self.names=[];self.embeddings=self.np.empty((0,128),dtype=self.np.float32)
        rows=read_gallery()
        examples=[]
        for name, vectors in rows.items():
            if not valid_name(name) or not isinstance(vectors,list) or not 1<=len(vectors)<=5:
                raise state.Error('Invalid face profile.')
            for row in vectors:
                v=self.np.asarray(row,dtype=self.np.float32)
                n=self.np.linalg.norm(v)
                if v.shape!=(128,) or not math.isfinite(n) or n<.001:raise state.Error('Invalid face profile.')
                examples.append(v/n);self.names.append(name)
        self.embeddings=self.np.asarray(examples,dtype=self.np.float32).reshape(-1,128)
        self.rev=rev

    def match(self,embedding):
        scores={}
        for name,score in zip(self.names,self.embeddings@embedding):
            scores[name]=max(scores.get(name,-1),float(score))
        ranking=sorted(scores.items(),key=lambda r:r[1],reverse=True)
        if not ranking or ranking[0][1]<.55 or (len(ranking)>1 and ranking[0][1]-ranking[1][1]<.09):
            return '',None
        return ranking[0]

    def infer(self,frame):
        self.reload()
        h,w=frame.shape[:2]
        for row in self.detections(frame):
            x,y,dw,dh=map(float,row[:4])
            if min(dw,dh)<45:continue
            embedding=self.embedding(frame,row)
            name,similarity=self.match(embedding) if self.names else ('',None)
            loc=tuple(round(max(0,min(1,k)),3) for k in (y/h,x/w,(y+dh)/h,(x+dw)/w))
            yield dict(label='face',score=round(100*float(row[-1])),box=loc,
                       description=name or 'Unknown face',face_name=name,similarity=similarity,
                       _vector=None if name else embedding.tolist())


def tesseract_args():
    candidate=db.ROOT/'.tesseract/usr/bin/tesseract'
    if candidate.is_file():
        lib=db.ROOT/'.tesseract/usr/lib/x86_64-linux-gnu'
        data=next(iter((db.ROOT/'.tesseract/usr/share/tesseract-ocr').glob('*/tessdata')),None)
        if data:
            return [str(candidate),'--tessdata-dir',str(data)],{**os.environ,'LD_LIBRARY_PATH':str(lib),'OMP_THREAD_LIMIT':'1'}
    return ['tesseract'],{**os.environ,'OMP_THREAD_LIMIT':'1'}


def ocr(frame,cv):
    if frame.shape[0]<12 or frame.shape[1]<40:return '',0
    gray=cv.cvtColor(frame,cv.COLOR_BGR2GRAY)
    scale=64/gray.shape[0]
    gray=cv.resize(gray,None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
    gray=cv.copyMakeBorder(gray,12,12,12,12,cv.BORDER_CONSTANT,value=255)
    ok,img=cv.imencode('.png',gray)
    if not ok:return '',0
    command,env=tesseract_args()
    p=subprocess.run([*command,'stdin','stdout','-l','eng','--psm','7',
                      '-c','tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789','tsv'],
                     input=img.tobytes(),capture_output=True,timeout=2,env=env)
    if p.returncode:return '',0
    words=[]
    for row in p.stdout.decode('utf-8','replace').splitlines()[1:]:
        parts=row.split('\t',11)
        try:
            if len(parts)==12 and parts[0]=='5' and parts[11].strip():
                words.append((parts[11],float(parts[10])))
        except ValueError:continue
    code=''.join(s for s,_ in words).strip().upper()
    score=min((n for _,n in words),default=0)
    return (code,round(score)) if PLATE.fullmatch(code) and score>=68 else ('',0)


class Plates:
    def __init__(self):
        if not model_catalog.installed():raise state.Error('Plate model not installed.')
        import cv2 as cv
        import numpy as np
        import openvino as ov
        self.cv,self.np=cv,np
        command,env=tesseract_args()
        langs=subprocess.run([*command,'--list-langs'],capture_output=True,timeout=4,env=env,check=True)
        if b'eng' not in langs.stdout.splitlines():raise state.Error('Tesseract English language data unavailable.')
        self.det=ov.Core().compile_model(str(model_catalog.path('xml')),'CPU',{'INFERENCE_NUM_THREADS':2})

    def infer(self,frame):
        h,w=frame.shape[:2]
        img=self.cv.resize(frame,(300,300))[None,...].astype(self.np.float32)
        rows=self.det([img])[self.det.output(0)].reshape(-1,7)
        for _,cls,conf,x1,y1,x2,y2 in sorted(rows,key=lambda r:-float(r[2]))[:20]:
            if conf<.65 or int(cls)!=2:continue
            a,b,c,d=[max(0,min(1,float(k))) for k in (x1,y1,x2,y2)]
            x,y,X,Y=int(a*w),int(b*h),int(c*w),int(d*h)
            if X-x<40 or Y-y<12:continue
            # Pad within the image to retain edge characters.
            pad=max(2,round((Y-y)*.10))
            crop=frame[max(0,y-pad):min(h,Y+pad),max(0,x-pad):min(w,X+pad)]
            code,score=ocr(crop,self.cv)
            if code:yield dict(label='license_plate',score=score,box=(b,a,d,c),description=code,plate=code)


class Confirmation:
    """Two distinct frames, per camera/value; held objects generate one event."""
    def __init__(self):
        self.pending={}

    def seen(self,cam,event,at):
        for k,(last,emitted) in list(self.pending.items()):
            if at-last>120:del self.pending[k]
        label=event['label']
        value=event.get('plate') or event.get('face_name')
        if not value:
            # Unknown faces are not assigned a reusable biometric identity.
            y,x,Y,X=event['box']
            value=(int((y+Y)*3),int((x+X)*3))
        key=(cam,label,value)
        last,emitted=self.pending.get(key,(-1e9,False))
        if at-last<1:return False
        gap=at-last
        if gap>90:emitted=False
        publish=1<=gap<=35 and not emitted
        self.pending[key]=(at,emitted or publish)
        return publish


def sample(cam):
    import cv2
    import numpy as np
    p=subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-rtsp_transport','tcp',
                      '-analyzeduration','600000','-probesize','524288','-threads','1','-i',local_url(cam+'_main'),
                      '-an','-frames:v','1','-vf',"scale='min(iw,1600)':-2",'-filter_threads','1',
                      '-c:v','mjpeg','-threads','1','-f','image2pipe','pipe:1'],
                     capture_output=True,timeout=7)
    if p.returncode or not p.stdout:return None
    return cv2.imdecode(np.frombuffer(p.stdout,dtype=np.uint8),cv2.IMREAD_COLOR)


def worker(channels,labels,event,observe,status):
    from . import diagnostics
    engines={}
    confirmer=Confirmation()
    last_health={}
    kinds=[(label,Factory) for label,Factory in (('face',Faces),('license_plate',Plates)) if label in labels]
    retry={}
    while channels and kinds:
        for cam in channels:
            for label,Factory in kinds:
                if label not in engines and time.monotonic()>=retry.get(label,0):
                    try:engines[label]=Factory();status[label]='Ready'
                    except Exception as exc:
                        status[label]='Unavailable: check recognition dependencies and model files'
                        diagnostics.log('ai','recognition_unavailable',label+' · '+type(exc).__name__,'warning')
                        retry[label]=time.monotonic()+60
            if engines:
                try:
                    frame=sample(cam)
                    if frame is not None:
                        now=time.time()
                        for label,engine in engines.items():
                            try:
                                for found in engine.infer(frame):
                                    observe(cam,now)
                                    if confirmer.seen(cam,found,now):
                                        vector=found.pop('_vector',None)
                                        try:
                                            crop=identities.crop_image(frame,found['box'],engine.cv)
                                            eid=identities.snapshot(label,found,crop,vector,now)
                                            if eid:found['recognition_id']=eid
                                        except (OSError,state.Error,identities.sqlite3.Error):
                                            diagnostics.log('ai','recognition_thumbnail_unavailable',label,'warning')
                                        event(cam,found,now)
                                status[label]='Ready'
                            except Exception as exc:
                                status[label]='Inference error: check model or face library'
                                if time.monotonic()-last_health.get(label,-1000)>60:
                                    diagnostics.log('ai','recognition_error',label+' · '+type(exc).__name__,'warning')
                                    last_health[label]=time.monotonic()
                except (OSError,ValueError,subprocess.TimeoutExpired):pass
            time.sleep(3)


def valid_name(name):
    return isinstance(name,str) and name==name.strip() and 1<=len(name)<=64 and all(c.isprintable() for c in name)


def cli():
    p=argparse.ArgumentParser(description='Local Eagle recognition and consent-based face enrollment')
    sub=p.add_subparsers(dest='action',required=True)
    sub.add_parser('provision');sub.add_parser('list')
    for action in ('enroll','remove'):
        cmd=sub.add_parser(action);cmd.add_argument('name')
        if action=='enroll':cmd.add_argument('photo',type=Path)
    a=p.parse_args()
    if a.action=='provision':return provision()
    if a.action=='list':
        for name in sorted(read_gallery()):print(name)
        return
    if not valid_name(a.name):p.error('Invalid profile name.')
    import fcntl
    with os.fdopen(os.open(db.ROOT/'.face-library.lock',os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600),'w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        rows=read_gallery()
        if a.action=='remove':rows.pop(a.name,None)
        else:
            if len(rows)>=MAX_PROFILES and a.name not in rows:p.error('Face library is full.')
            if a.photo.stat().st_size>10_000_000:p.error('Photo too large.')
            f=Faces()
            frame=f.cv.imread(str(a.photo))
            if frame is None:p.error('Could not decode photo.')
            h,w=frame.shape[:2]
            if max(h,w)>1200:frame=f.cv.resize(frame,(round(w*1200/max(h,w)),round(h*1200/max(h,w))))
            faces=f.detections(frame)
            if len(faces)!=1 or min(faces[0][2:4])<70:p.error('Use exactly one clear, front-facing portrait.')
            entries=rows.setdefault(a.name,[])
            if len(entries)>=5:p.error('Five samples already enrolled. Remove profile and enroll again.')
            entries.append(f.embedding(frame,faces[0]).tolist())
        state.atomic(db.ROOT/GALLERY,json.dumps(rows,ensure_ascii=False).encode())
    print('Face library updated. Photos were not copied.')


if __name__=='__main__':
    cli()
