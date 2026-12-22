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
from . import state, model_catalog, identities, plate_region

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


def portrait_quality(frame,row,cv,minimum=70,strict=True):
    """Return quality (0..100), or None when a head/profile is not a usable portrait."""
    import numpy as np
    h,w=frame.shape[:2]
    a=np.asarray(row,dtype=float)
    if a.size<15 or not np.isfinite(a[:15]).all():return None
    x,y,bw,bh=a[:4];conf=float(a[14])
    if min(bw,bh)<minimum or conf<.70 or x<0 or y<0 or x+bw>w or y+bh>h:return None
    pts=a[4:14].reshape(5,2)
    if not ((pts[:,0]>=x)&(pts[:,0]<=x+bw)&(pts[:,1]>=y)&(pts[:,1]<=y+bh)).all():return None
    eye0,eye1=sorted(pts[:2],key=lambda z:z[0]);nose=pts[2];mouth0,mouth1=sorted(pts[3:5],key=lambda z:z[0])
    def symmetry(u,v):
        d=v-u;den=float(d@d)
        if den<1:return 0.
        p=float((nose-u)@d/den)
        return max(0.,1-2*abs(p-.5))
    es,ms=symmetry(eye0,eye1),symmetry(mouth0,mouth1)
    span=float(np.linalg.norm(eye1-eye0))/bw
    tilt=math.degrees(math.atan2(abs(eye1[1]-eye0[1]),max(.0001,abs(eye1[0]-eye0[0]))))
    eye_y=(eye0[1]+eye1[1])/2;mouth_y=(mouth0[1]+mouth1[1])/2
    if not eye_y<nose[1]<mouth_y or mouth_y-eye_y<.20*bh:return None
    if strict and (es<.55 or ms<.25 or span<.22 or tilt>20):return None
    if not strict and (span<.18 or tilt>25):return None
    left,top,right,bottom=x-.20*bw,y-.30*bh,x+1.20*bw,y+1.15*bh
    coverage=max(0,min(w,right)-max(0,left))*max(0,min(h,bottom)-max(0,top))/((right-left)*(bottom-top))
    if coverage<.95:return None
    cut=frame[int(y):min(h,math.ceil(y+bh)),int(x):min(w,math.ceil(x+bw))]
    if not cut.size:return None
    normalized=cv.resize(cv.cvtColor(cut,cv.COLOR_BGR2GRAY),(112,112))
    blur=float(cv.Laplacian(normalized,cv.CV_64F).var())
    quality=.30*es+.12*ms+.12*min(1,span/.30)+.14*max(0,1-tilt/30)+.10*min(1,min(bw,bh)/100)+.08*min(1,math.log1p(blur)/math.log(121))+.08*conf+.06*min(1,coverage)
    return round(quality*100,2)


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

    def infer(self,frame,minimum=70,review=False):
        self.reload()
        h,w=frame.shape[:2]
        for row in self.detections(frame):
            x,y,dw,dh=map(float,row[:4])
            quality=portrait_quality(frame,row,self.cv,minimum)
            if quality is None:
                if not review:continue
                visual=portrait_quality(frame,row,self.cv,minimum,strict=False)
                if visual is None:continue
                loc=tuple(round(max(0,min(1,k)),3) for k in (y/h,x/w,(y+dh)/h,(x+dw)/w))
                # Operator asked to examine this frame: display review-only profile,
                # but never produce a biometric vector or confirm an identity from it.
                yield dict(label='face',score=round(100*float(row[-1])),box=loc,description='Face candidate · profile only',face_name='',similarity=None,review_only=True,_quality=visual,_vector=None)
                continue
            embedding=self.embedding(frame,row)
            name,similarity=self.match(embedding) if self.names else ('',None)
            loc=tuple(round(max(0,min(1,k)),3) for k in (y/h,x/w,(y+dh)/h,(x+dw)/w))
            yield dict(label='face',score=round(100*float(row[-1])),box=loc,
                       description=name or 'Unknown face',face_name=name,similarity=similarity,
                       _quality=quality,_vector=embedding.tolist())


    def infer_review(self,frame):
        """A human-selected small-but-frontal candidate, never a confirmed identity."""
        self.det.setScoreThreshold(.70)
        try:return list(self.infer(frame,minimum=45,review=True))
        finally:self.det.setScoreThreshold(.85)

    def infer_roi(self,frame,parent):
        """Bounded fallback on an existing Person box, only for archived face jobs."""
        if len(parent)!=4:return
        y,x,Y,X=parent
        h,w=frame.shape[:2]
        if not (0<=y<Y<=1 and 0<=x<X<=1):return
        x1,x2=max(0,int((x-.09)*w)),min(w,int((X+.09)*w))
        y1,y2=max(0,int((y-.12)*h)),min(h,int((y+.65*(Y-y)+.12)*h))
        if x2-x1<16 or y2-y1<16:return
        cut=frame[y1:y2,x1:x2]
        hh,ww=cut.shape[:2]
        scale=min(2.,max(1.,480/min(hh,ww)))
        if scale>1:cut=self.cv.resize(cut,None,fx=scale,fy=scale,interpolation=self.cv.INTER_LINEAR)
        sy,sx=cut.shape[0]/hh,cut.shape[1]/ww
        self.reload()
        self.det.setScoreThreshold(.70)
        try:rows=self.detections(cut)
        finally:self.det.setScoreThreshold(.85)
        for row in rows:
            xx,yy,dw,dh=map(float,row[:4])
            # Upscaling must not make a too-small original face eligible.
            original=row.copy()
            original[0],original[1],original[2],original[3]=x1+xx/sx,y1+yy/sy,dw/sx,dh/sy
            original[4:14:2]=x1+original[4:14:2]/sx
            original[5:14:2]=y1+original[5:14:2]/sy
            quality=portrait_quality(frame,original,self.cv)
            if quality is None:continue
            loc=tuple(round(max(0,min(1,k)),3) for k in ((y1+yy/sy)/h,(x1+xx/sx)/w,(y1+(yy+dh)/sy)/h,(x1+(xx+dw)/sx)/w))
            embedding=self.embedding(cut,row)
            name,similarity=self.match(embedding) if self.names else ('',None)
            yield dict(label='face',score=round(100*float(row[-1])),box=loc,
                       description=name or 'Unknown face',face_name=name,similarity=similarity,
                       _quality=quality,_vector=embedding.tolist())


def tesseract_args():
    candidate=db.ROOT/'.tesseract/usr/bin/tesseract'
    if candidate.is_file():
        lib=db.ROOT/'.tesseract/usr/lib/x86_64-linux-gnu'
        data=next(iter((db.ROOT/'.tesseract/usr/share/tesseract-ocr').glob('*/tessdata')),None)
        if data:
            return [str(candidate),'--tessdata-dir',str(data)],{**os.environ,'LD_LIBRARY_PATH':str(lib),'OMP_THREAD_LIMIT':'1'}
    return ['tesseract'],{**os.environ,'OMP_THREAD_LIMIT':'1'}


def ocr(frame,cv,region='universal',languages=('eng',)):
    profile=plate_region.PROFILES[region]
    language=profile['language']
    if not set(language.split('+')).issubset(languages):return '',0,''
    if frame.shape[0]<12 or frame.shape[1]<40:return '',0,''
    gray=cv.cvtColor(frame,cv.COLOR_BGR2GRAY)
    scale=min(3.,64/gray.shape[0])
    gray=cv.resize(gray,None,fx=scale,fy=scale,interpolation=cv.INTER_CUBIC)
    gray=cv.copyMakeBorder(gray,12,12,12,12,cv.BORDER_CONSTANT,value=255)
    ok,img=cv.imencode('.png',gray)
    if not ok:return '',0,''
    command,env=tesseract_args()
    # No character whitelist: unexpected glyphs must reject a reading, not be silently removed.
    p=subprocess.run([*command,'stdin','stdout','-l',language,'--psm',str(profile['psm']),'tsv'],
                     input=img.tobytes(),capture_output=True,timeout=2,env=env)
    if p.returncode:return '',0,''
    words=[]
    for row in p.stdout.decode('utf-8','replace').splitlines()[1:]:
        parts=row.split('\t',11)
        try:
            if len(parts)==12 and parts[0]=='5' and parts[11].strip():
                words.append((parts[11],float(parts[10])))
        except ValueError:continue
    raw=' '.join(s for s,_ in words).strip()
    score=min((n for _,n in words),default=0)
    code=plate_region.normalize(raw,region)
    return (code,round(score),raw) if code and score>=68 else ('',0,raw)


class RegionalOCRUnavailable(RuntimeError):
    pass


class Plates:
    def __init__(self):
        if not model_catalog.installed():raise state.Error('Plate model not installed.')
        import cv2 as cv
        import numpy as np
        import openvino as ov
        self.cv,self.np=cv,np
        command,env=tesseract_args()
        langs=subprocess.run([*command,'--list-langs'],capture_output=True,timeout=4,env=env,check=True)
        self.languages=frozenset(langs.stdout.decode().splitlines()[1:])
        if 'eng' not in self.languages:raise state.Error('Tesseract English language data unavailable.')
        self.det=ov.Core().compile_model(str(model_catalog.path('xml')),'CPU',{'INFERENCE_NUM_THREADS':2})

    def candidates(self,frame,region,parent):
        h,w=frame.shape[:2]
        img=self.cv.resize(frame,(300,300))[None,...].astype(self.np.float32)
        rows=self.det([img])[self.det.output(0)].reshape(-1,7)
        for _,cls,conf,x1,y1,x2,y2 in sorted(rows,key=lambda r:-float(r[2]))[:20]:
            if conf<.65 or int(cls)!=2:continue
            a,b,c,d=[max(0,min(1,float(k))) for k in (x1,y1,x2,y2)]
            if not plate_region.geometry((c-a)*w,(d-b)*h,region):continue
            if parent is not None:
                yy,xx,YY,XX=parent
                if not (xx-.06<=(a+c)/2<=XX+.06 and yy-.06<=(b+d)/2<=YY+.06):continue
            yield b,a,d,c

    def geometry_candidates(self,frame,region,parent):
        # Use no full-frame contour scan: deferred vehicle ROI only. Axis-aligned
        # rectangular outlines are candidate proposals, not country identification.
        if parent is None:return
        y,x,Y,X=parent;h,w=frame.shape[:2]
        if not (0<=y<Y<=1 and 0<=x<X<=1):return
        x1,x2=int(x*w),int(X*w);y1,y2=int(y*h),int(Y*h)
        if x2-x1<40 or y2-y1<12:return
        crop=frame[y1:y2,x1:x2]
        scale=min(1.,640/max(crop.shape[:2]))
        if scale<1:crop=self.cv.resize(crop,None,fx=scale,fy=scale)
        gray=self.cv.cvtColor(crop,self.cv.COLOR_BGR2GRAY)
        edge=self.cv.Canny(gray,70,180)
        contours,_=self.cv.findContours(edge,self.cv.RETR_LIST,self.cv.CHAIN_APPROX_SIMPLE)
        candidates=[]
        sy,sx=gray.shape[0]/(y2-y1),gray.shape[1]/(x2-x1)
        for contour in sorted(contours,key=self.cv.contourArea,reverse=True)[:80]:
            xx,yy,ww,hh=self.cv.boundingRect(contour)
            if ww*hh>gray.size*.35 or not plate_region.geometry(ww/sx,hh/sy,region):continue
            area=self.cv.contourArea(contour)/(ww*hh)
            if area<.55:continue
            box=((y1+yy/sy)/h,(x1+xx/sx)/w,(y1+(yy+hh)/sy)/h,(x1+(xx+ww)/sx)/w)
            if any(abs(box[0]-q[0])+abs(box[1]-q[1])+abs(box[2]-q[2])+abs(box[3]-q[3])<.06 for _,q in candidates):continue
            candidates.append((area,box))
        for _,box in sorted(candidates,reverse=True)[:3]:yield box

    def infer(self,frame):
        yield from self.infer_vehicle(frame,None)

    def infer_vehicle(self,frame,parent):
        region=plate_region.selected()
        if not set(plate_region.PROFILES[region]['language'].split('+')).issubset(self.languages):
            raise RegionalOCRUnavailable('Regional OCR language data unavailable: '+region)
        h,w=frame.shape[:2]
        def read(box,source):
            b,a,d,c=box
            x,y,X,Y=int(a*w),int(b*h),int(c*w),int(d*h)
            pad=max(2,round((Y-y)*.10))
            crop=frame[max(0,y-pad):min(h,Y+pad),max(0,x-pad):min(w,X+pad)]
            code,score,raw=ocr(crop,self.cv,region,self.languages)
            if code:
                return dict(label='license_plate',score=score,box=box,description=code,plate=code,
                            plate_raw=raw,plate_region=region,plate_source=source)
        found=False
        for i,box in enumerate(self.candidates(frame,region,parent)):
            if i>=3:break
            hit=read(box,'model')
            if hit:found=True;yield hit
        if not found:
            for box in self.geometry_candidates(frame,region,parent):
                hit=read(box,'geometry')
                if hit and hit['score']>=80:yield hit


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
