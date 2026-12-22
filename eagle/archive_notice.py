"""MediaMTX segment callback. No video decoding or archive network work."""
import json
import os
from pathlib import Path
import re
import time
import credentials as db
from . import state

PATH=re.compile(r'(?:ingest/)?(cam[1-9][0-9]{0,5})_main')
FILE=re.compile(r'(\d{10})-(\d{6})\.mp4')

def notify(path,segment,now=None):
    channel=PATH.fullmatch(path)
    clip=FILE.fullmatch(Path(segment).name)
    if not channel or not clip:return False
    now=time.time() if now is None else now
    start=int(clip[1])+int(clip[2])/1e6
    if not 0<=now-start<=1200:return False
    cam=channel[1]
    state.atomic(db.ROOT/('.eagle-archive-ready-'+cam),json.dumps({'start':start,'closed':now}).encode())
    # The original local recognition notice always takes precedence.
    # Avoid extra imports or DB work entirely when SFTP is not configured.
    if (db.ROOT/'eagle-sftp-archive.json').is_file():
        try:
            from . import sftp_service
            sftp_service.on_segment_complete(cam,segment)
        except Exception:
            pass  # optional archival failure never disrupts recording
    return True

if __name__=='__main__':
    try:notify(os.getenv('MTX_PATH',''),os.getenv('MTX_SEGMENT_PATH',''))
    except (OSError,ValueError):pass  # Callback failure must not disrupt the recorder.
