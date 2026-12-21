"""Read-only release discovery for the pinned public Eagle repository."""
import json
import re
import threading
import time
from pathlib import Path
from urllib import request
import webssh

REPO = 'SharipovIgor/EagleNVR'
FEED = 'https://api.github.com/repos/' + REPO + '/releases?per_page=30'
TAG = re.compile(r'v(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})(?:-(dev|alpha|beta|rc)\.(0|[1-9]\d{0,5}))?')
ORDER = {'dev':0,'alpha':1,'beta':2,'rc':3,None:4}
VERSION = Path(__file__).resolve().parent.parent / 'VERSION'
MAX_BYTES = 1_048_576
_lock = threading.Lock()
_scan = threading.Lock()
_cache = {}
_requested = threading.Event()

class FixedOrigin(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise OSError('Unexpected GitHub API redirect')

def semver(tag):
    m = TAG.fullmatch(tag) if isinstance(tag,str) else None
    if m:
        major,minor,patch,channel,rev=m.groups()
        return (int(major),int(minor),int(patch),ORDER[channel],int(rev or 0))

def candidates(rows, current):
    installed = semver(current)
    if not isinstance(rows,list) or installed is None:
        raise ValueError('Invalid release feed or installed version')
    best={}
    for row in rows[:30]:
        if not isinstance(row,dict) or row.get('draft') is not False:
            continue
        tag=row.get('tag_name')
        key=semver(tag)
        if key is None or key<=installed:
            continue
        test=row.get('prerelease') is True
        if not isinstance(row.get('prerelease'),bool) or test!=(key[3]<4):
            continue
        channel='test' if test else 'stable'
        if channel in best and best[channel][0]>=key:
            continue
        best[channel]=(key,dict(tag=tag,url='https://github.com/'+REPO+'/releases/tag/'+tag))
    return {channel:val[1] for channel,val in best.items()}

def fetch():
    q=request.Request(FEED,headers={'Accept':'application/vnd.github+json','User-Agent':'EagleNVR-release-check'})
    with request.build_opener(FixedOrigin()).open(q,timeout=5) as resp:
        body=resp.read(MAX_BYTES+1)
        if len(body)>MAX_BYTES:
            raise ValueError('Release feed too large')
    return json.loads(body)

def snapshot():
    with _lock:
        return dict(_cache)

def refresh():
    current=VERSION.read_text().strip()
    with _scan:
        now=time.time()
        if now-snapshot().get('checked',0)<300:
            return
        try:
            status=dict(current=current,checked=now,offers=candidates(fetch(),current),error=False)
        except (OSError,ValueError):
            status={**snapshot(),'current':current,'checked':now,'error':True}
        with _lock:
            _cache.update(status)

def periodic():
    while True:
        try:
            refresh()
        except OSError:
            pass
        _requested.wait(21600)
        _requested.clear()

def api(handler,data,users):
    if handler.role!='admin' or not handler.web_identity or handler.web_identity!=webssh.identity(handler.user,users().get(handler.user)):
        return handler.reply({'error':'Administrator required.'},403)
    try:
        webssh.origin(handler,required=handler.command!='GET')
    except webssh.Problem as e:
        return handler.reply({'error':str(e)},403)
    if handler.command!='GET':
        if data!={'action':'scan'}:
            return handler.reply({'error':'Invalid request.'},400)
        _requested.set()
    return handler.reply({**snapshot(),'current':VERSION.read_text().strip()})
