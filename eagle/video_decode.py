"""Explicit Intel/AMD VAAPI opt-in; safe CPU baseline without a render node."""
import os
import re

def vaapi_args():
    dev=os.environ.get('EAGLE_VAAPI_DEVICE','')
    if not re.fullmatch(r'/dev/dri/renderD[0-9]+',dev) or not os.access(dev,os.R_OK|os.W_OK):
        return []
    return ['-hwaccel','vaapi','-hwaccel_device',dev]
