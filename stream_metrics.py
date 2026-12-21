"""Measure actual video payload received from each camera, not configured bitrate."""
import time
from credentials import read,save
class StreamMeter:
    def __init__(self,path,expected_fps):
        self.path=path;self.expected_fps=expected_fps;self.start=time.monotonic();self.last=None;self.frames=0;self.bytes=0;self.max_gap=0
    def frame(self,size):
        now=time.monotonic()
        if self.last is not None:self.max_gap=max(self.max_gap,now-self.last)
        self.last=now;self.frames+=1;self.bytes+=size
        elapsed=now-self.start
        if elapsed>=4:
            try:save(self.path+'.metrics.json',{'at':time.time(),'kbps':round(self.bytes*8/elapsed/1000,1),'fps':round(self.frames/elapsed,1),'expected_fps':self.expected_fps,'max_gap_ms':round(self.max_gap*1000),'window_seconds':round(elapsed,1)})
            except OSError:pass
            self.start=now;self.frames=0;self.bytes=0;self.max_gap=0
def stream_status(path):
    d=read(path+'.metrics.json',{})
    if not d or time.time()-d.get('at',0)>12:return {'state':'no_recent_video','kbps':None,'fps':None}
    return {**d,'state':'receiving'}
