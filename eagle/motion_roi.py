"""Local motion regions and bounded, original-coordinate ROI inference."""
import math
from .detection_schedule import motion_delta

VEHICLES=frozenset(('car','truck','bus','motorcycle','bicycle'))

def box_area(box):
    return max(0,box[2]-box[0])*max(0,box[3]-box[1])

def clip_box(box):
    if len(box)!=4 or any(not math.isfinite(v) for v in box):return None
    clipped=[round(max(0.,min(1.,float(v))),4) for v in box]
    return clipped if box_area(clipped)>0 else None

def iou(a,b):
    intersection=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return intersection/max(1e-9,box_area(a)+box_area(b)-intersection)

def components(np,current,previous,sensitivity,included=None):
    if previous is None:return np.zeros(current.shape,dtype=bool),[]
    changed=motion_delta(np,current,previous,sensitivity,included)
    if not changed.any():return changed,[]
    import cv2
    grown=cv2.dilate(changed.astype(np.uint8),np.ones((3,3),dtype=np.uint8),iterations=1)
    count,labels,stats,_=cv2.connectedComponentsWithStats(grown,connectivity=8)
    h,w=changed.shape;regions=[]
    for k in range(1,count):
        x,y,W,H,_=stats[k]
        support=changed[y:y+H,x:x+W]&(labels[y:y+H,x:x+W]==k)
        ys,xs=np.nonzero(support)
        if len(xs)<3:continue
        # Use actual changed pixels, not dilated bounds.
        box=[(y+int(ys.min()))/h,(x+int(xs.min()))/w,(y+int(ys.max())+1)/h,(x+int(xs.max())+1)/w]
        regions.append(dict(box=box,cells=len(xs)))
    return changed,sorted(regions,key=lambda r:r['cells'],reverse=True)

def choose_roi(regions,width,height):
    # Zoom compact real motion patches, not camera-wide lighting changes.
    candidates=[r for r in regions if box_area(r['box'])<=.25]
    if not candidates:return None
    r=max(candidates,key=lambda r:r['cells'])
    y,x,Y,X=r['box']
    side=min(width,height,max(144,round(max((Y-y)*height,(X-x)*width)*2.4)))
    if side>=height*.98 and (Y-y)>.80:return None
    cx=(x+X)*width/2;cy=(y+Y)*height/2
    left=max(0,min(width-side,round(cx-side/2)));top=max(0,min(height-side,round(cy-side/2)))
    return top,left,top+side,left+side

def map_box(box,roi,width,height):
    box=clip_box(box)
    if box is None:return None
    t,l,B,R=roi;y,x,Y,X=box
    return clip_box([(t+y*(B-t))/height,(l+x*(R-l))/width,(t+Y*(B-t))/height,(l+X*(R-l))/width])

def motion_support(np,box,changed):
    # Evidence inside the object's core, not motion elsewhere in the scene.
    H,W=changed.shape;y,x,Y,X=box
    by=max(0,min(H-1,math.floor((y+(Y-y)*.12)*H)))
    bx=max(0,min(W-1,math.floor((x+(X-x)*.12)*W)))
    ey=max(by+1,min(H,math.ceil((Y-(Y-y)*.12)*H)))
    ex=max(bx+1,min(W,math.ceil((X-(X-x)*.12)*W)))
    cells=changed[by:ey,bx:ex]
    n=int(np.count_nonzero(cells))
    return n,n/max(1,cells.size)

def appearance_changed(np,box,frame,reference):
    """Reject motion in the vacated location of a foreground object.

    Comparing the exact current coordinates with a pre-motion reference
    avoids treating a revealed, unchanged parked car as a fresh vehicle.
    """
    if reference is None:return False
    h,w=frame.shape[:2]
    y,x,Y,X=box
    sy,sx=max(0,round(y*h)),max(0,round(x*w));ey,ex=min(h,round(Y*h)),min(w,round(X*w))
    if ey-sy<4 or ex-sx<4:return False
    ys=np.linspace(sy,ey-1,16).astype(int);xs=np.linspace(sx,ex-1,16).astype(int)
    a=frame[ys[:,None],xs[None,:]].astype(np.float32)
    b=reference[ys[:,None],xs[None,:]].astype(np.float32)
    delta=a-b;delta-=np.median(delta,axis=(0,1))
    return float(np.mean(np.abs(delta)))>=7.0 or float(np.mean(np.max(np.abs(delta),axis=2)>22))>=.12

def annotate(np,row,changed,from_roi=False,frame=None,reference=None):
    box=clip_box(row['box'])
    if box is None:return None
    out={**row,'box':box}
    if row.get('label')=='pet' and from_roi:
        n,ratio=motion_support(np,box,changed)
        if n<3:return None
    if row.get('label') in VEHICLES:
        n,ratio=motion_support(np,box,changed)
        actual_change=appearance_changed(np,box,frame,reference) if frame is not None else True
        out['_local_motion']=actual_change and n>=3 and ratio>=.045
        # Huge foreground detections additionally require movement of their
        # own geometry; traffic in the distant strip is not sufficient.
        out['_motion_verified']=actual_change and n>=3 and ratio>=(.065 if from_roi else .10) and box_area(box)<.24
    return out

def merge(full,roi):
    # Prefer a motion-aligned crop over a duplicate full-frame candidate.
    # Keep small moving objects even if contained in a large parked detection.
    result=list(roi)
    for row in full:
        match=next((i for i,old in enumerate(result) if old['label']==row['label'] and old.get('species')==row.get('species') and iou(row['box'],old['box'])>=.5),None)
        if match is None:result.append(row)
        else:
            old=result[match]
            if (bool(row.get('_motion_verified')),row['score'])>(bool(old.get('_motion_verified')),old['score']):result[match]=row
    return result

class Budget:
    """At most two extra inferences per second and one per camera per second."""
    def __init__(self):
        self.last=float('-inf');self.camera={}
    def allow(self,cam,now):
        if now-self.last<.5 or now-self.camera.get(cam,float('-inf'))<.95:return False
        self.last=now;self.camera[cam]=now;return True

def movement(old,new):
    a,b=old['box'],new['box']
    ay,ax=(a[0]+a[2])/2,(a[1]+a[3])/2
    by,bx=(b[0]+b[2])/2,(b[1]+b[3])/2
    displacement=math.hypot(by-ay,bx-ax)
    size_change=abs(math.sqrt(box_area(a))-math.sqrt(box_area(b)))
    return displacement>=.06 or size_change>=.10

def center(box):
    return (box[0]+box[2])/2,(box[1]+box[3])/2

def follow_score(old,new,now):
    dt=now-old['seen']
    if not old.get('motion_seen') or not new.get('_motion_verified') or not 0<dt<=2.5:return 0
    a,b=old['box'],new['box'];aa,bb=box_area(a),box_area(b)
    if not aa or not .30<=bb/aa<=3.0:return 0
    ay,ax=center(a);by,bx=center(b);dy,dx=by-ay,bx-ax
    # At one frame per second, road traffic can cross most of the image
    # between two detections. Only allow a continuity match in a plausible
    # vertical band, with compatible size and established motion direction.
    if abs(dy)>max(.09,min(.18,math.sqrt(aa)*.9)):return 0
    span=min(.80,.45*dt+.05)
    if abs(dx)>span:return 0
    vx=old.get('vx',0.)
    if abs(vx)>.035 and abs(dx)>.04 and dx*vx<0:return 0
    if abs(vx)>.035:
        predicted=ax+vx*dt
        if predicted<-.15 or predicted>1.15:return 0
        if abs(bx-predicted)>.31:return 0
    distance=math.hypot(dy,dx)
    return .25+.035*max(0,1-distance/span)

def detect_frame(np,detector,frame,changed,labels,threshold,roi=None,reference=None):
    """Same full-frame and localized inference used by runtime and replay."""
    import cv2
    height,width=frame.shape[:2]
    rgb=cv2.resize(frame,(300,300),interpolation=cv2.INTER_LINEAR).tobytes()
    full=[x for e in detector.infer(rgb,labels,threshold) if (x:=annotate(np,e,changed,frame=frame,reference=reference)) is not None]
    local=[]
    roi_labels=[label for label in labels if label in VEHICLES or label=='pet']
    if roi is not None and roi_labels:
        top,left,bottom,right=roi
        crop=cv2.resize(frame[top:bottom,left:right],(300,300),interpolation=cv2.INTER_LINEAR).tobytes()
        for e in detector.infer(crop,roi_labels,threshold):
            box=map_box(e['box'],roi,width,height)
            if box is None:continue
            row=annotate(np,{**e,'box':box},changed,True,frame,reference)
            if row is not None:local.append(row)
    return merge(full,local)
