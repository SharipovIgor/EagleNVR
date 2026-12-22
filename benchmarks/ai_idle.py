"""Replay a deterministic four-camera 1 fps sample with the real CPU model.

Run from checkout root: python -m benchmarks.ai_idle
No decoder, network, face/plate models, disk or browser involved in the timing.
"""
import json
import statistics
import time

import numpy as np

from eagle.ai import Detector, motion_score
from eagle.detection_schedule import MotionGate, motion_regions


def frames(active):
    dark=np.zeros((300,300,3),dtype=np.uint8)
    bright=dark.copy()
    bright[55:110,100:170]=220
    return [((t,cam), (bright if active and cam==0 and 15<=t<27 and t%2 else dark).tobytes())
            for t in range(60) for cam in range(4)]


def trial(model, inputs, gated):
    previous={}
    gates=[MotionGate(30) for _ in range(4)]
    count=0
    begin=time.process_time()
    for (t,cam),buffer in inputs:
        if gated:
            before=previous.get(cam)
            frame,_=motion_score(np,buffer,before,50)
            previous[cam]=frame
            due,_=gates[cam].step(t,motion_regions(np,frame,before,50))
            if not due:continue
        model.infer(buffer,['person','car','pet'],50)
        count+=1
    return count,time.process_time()-begin


def main():
    model=Detector('cpu')
    model.warmup()
    for name,active in [('idle',False),('one_active',True)]:
        inputs=frames(active)
        for label,gated in [('v1.0_schedule',False),('motion_first',True)]:
            result=[trial(model,inputs,gated) for _ in range(3)]
            print(json.dumps(dict(scene=name,schedule=label,inferences=result[0][0],
                                  cpu_seconds=round(statistics.median([x[1] for x in result]),4))),flush=True)


if __name__=='__main__':main()
