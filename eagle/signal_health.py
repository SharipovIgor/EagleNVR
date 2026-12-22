"""Debounced alarms for expected media only, and possible lens tampering."""
class SignalGate:
    """Independent debouncing for every expected camera/profile pair."""
    def __init__(self,loss=20,recovery=0):
        self.loss=loss;self.recovery=recovery;self.states={}
    def update(self,expected,now):
        events=[]
        for cam in list(self.states):
            if cam not in expected:self.states.pop(cam)
        for cam,streams in expected.items():
            states=self.states.setdefault(cam,{})
            for mode in list(states):
                if mode not in streams:states.pop(mode)
            lost=[];restored=[]
            for mode,receiving in streams.items():
                s=states.setdefault(mode,{'missing_since':None,'good_since':None,'lost':False})
                if receiving:
                    s['missing_since']=None
                    if s['good_since'] is None:s['good_since']=now
                    if s['lost'] and now-s['good_since']>=self.recovery:
                        s['lost']=False;restored.append(mode)
                else:
                    s['good_since']=None
                    if s['missing_since'] is None:s['missing_since']=now
                    if not s['lost'] and now-s['missing_since']>=self.loss:
                        s['lost']=True;lost.append(mode)
            if lost:events.append((cam,'signal_lost',', '.join(sorted(lost))))
            if restored:
                detail=', '.join(sorted(restored))+' restored' if any(s['lost'] for s in states.values()) else 'Expected streams restored'
                events.append((cam,'signal_restored',detail))
        return events
    def alarms(self):
        out={}
        for cam,states in self.states.items():
            bad=sorted(k for k,s in states.items() if s['lost'])
            if bad:
                out[cam]={'state':'lost' if len(bad)==len(states) else 'partial','streams':bad}
        return out


class TamperGate:
    """Suspected occlusion: persistent contrast AND edge collapse after a textured baseline.
    Dark/low-texture initial scenes are not considered tampered. This is an alert, not certainty.
    """
    def __init__(self,hold=18,recovery=8):
        self.hold=hold;self.recovery=recovery;self.baseline=None;self.samples=0
        self.since=None;self.good=None;self.alarm=False
    def update(self,np,frame,now):
        arr=frame.astype(float)
        contrast=float(np.percentile(arr,95)-np.percentile(arr,5))
        texture=float((np.mean(np.abs(np.diff(arr,axis=0)))+np.mean(np.abs(np.diff(arr,axis=1))))/2)
        if self.baseline is None:
            if contrast>=18 and texture>=3:self.baseline=(contrast,texture);self.samples=1
            return None
        bcontrast,btexture=self.baseline
        collapse=contrast<max(8,bcontrast*.22) and texture<max(1.5,btexture*.22)
        if self.samples<12:
            if not collapse:
                self.baseline=(.9*bcontrast+.1*contrast,.9*btexture+.1*texture)
                self.samples+=1
            return None
        if collapse:
            self.good=None
            if self.since is None:self.since=now
            if not self.alarm and now-self.since>=self.hold:
                self.alarm=True;return 'lens_obstructed'
        else:
            self.since=None
            if contrast>=bcontrast*.45 and texture>=btexture*.45:
                if self.good is None:self.good=now
                if self.alarm and now-self.good>=self.recovery:
                    self.alarm=False;return 'lens_restored'
                if not self.alarm:self.baseline=(.98*bcontrast+.02*contrast,.98*btexture+.02*texture)
            else:self.good=None
        return None
