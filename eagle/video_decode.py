"""Explicit Intel/AMD VAAPI opt-in; safe CPU baseline without a render node."""
import os
import re

def vaapi_args():
    dev=os.environ.get('EAGLE_VAAPI_DEVICE','')
    if not re.fullmatch(r'/dev/dri/renderD[0-9]+',dev) or not os.access(dev,os.R_OK|os.W_OK):
        return []
    return ['-hwaccel','vaapi','-hwaccel_device',dev]

def frame_format():
    """Opt-in benchmark path; RGB remains the known-good, color-accurate default."""
    return 'yuv420p' if os.environ.get('EAGLE_AI_FRAME_FORMAT')=='yuv420p' else 'rgb24'

def frame_bytes(fmt,width=300,height=300):
    pixels=width*height
    return pixels*3//2 if fmt=='yuv420p' else pixels*3

def motion_grid(np,buffer,fmt,width=300,height=300):
    ys=np.arange(60)*height//60
    xs=np.arange(60)*width//60
    if fmt=='yuv420p':
        return np.frombuffer(buffer,dtype=np.uint8,count=width*height).reshape(height,width)[ys[:,None],xs[None,:]].astype(np.int16)
    return np.frombuffer(buffer,dtype=np.uint8).reshape(height,width,3)[ys[:,None],xs[None,:]].astype(np.int16).mean(axis=2)

def rgb_bytes(np,buffer,fmt,width=300,height=300):
    if fmt=='rgb24':return bytes(buffer)
    import cv2
    return cv2.cvtColor(np.frombuffer(buffer,dtype=np.uint8).reshape(height*3//2,width),cv2.COLOR_YUV2RGB_I420).tobytes()
