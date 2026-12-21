"""Opaque, server-side HTTPS browser sessions. API Basic remains supported."""
import hashlib
import json
import secrets
import threading
import time
import credentials as db
from http.cookies import SimpleCookie

LOCK=threading.RLock()
SESSIONS={}
MAX_AGE=12*3600
REMEMBER_AGE=30*24*3600
STORE="remember-sessions.json"
COOKIE='__Host-eagle_session'
BROWSER='__Host-eagle_browser'

def cookies(h):
    jar=SimpleCookie()
    try:jar.load(h.headers.get('Cookie',''))
    except Exception:return {}
    return {k:v.value for k,v in jar.items()}

def fingerprint(row):
    return hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def persisted():
    raw=db.read(STORE,{})
    if not isinstance(raw,dict):return {}
    now=time.time()
    return {k:v for k,v in raw.items() if isinstance(v,list) and len(v)==3 and
            isinstance(v[2],(int,float)) and now<v[2]<=now+REMEMBER_AGE+60}


def forget(token):
    if not token:return
    rows=persisted()
    if rows.pop(token_hash(token),None) is not None:db.save(STORE,rows)


def issue(user,row,host_token=None,remember=False):
    now=time.monotonic()
    token=secrets.token_urlsafe(32)
    with LOCK:
        for k,v in list(SESSIONS.items()):
            if v[2]<=now:SESSIONS.pop(k,None)
        if len(SESSIONS)>=256:SESSIONS.pop(next(iter(SESSIONS)))
        lifetime=REMEMBER_AGE if remember else MAX_AGE
        SESSIONS[token]=(user,fingerprint(row),now+lifetime,host_token)
        if remember:
            rows=persisted()
            if len(rows)>=256:rows.pop(min(rows,key=lambda k:rows[k][2]))
            rows[token_hash(token)]=[user,fingerprint(row),time.time()+lifetime]
            db.save(STORE,rows)
    return token

def get(h,users):
    token=cookies(h).get(COOKIE,'')
    with LOCK:
        item=SESSIONS.get(token)
        if not item and len(token)==43:
            saved=persisted().get(token_hash(token))
            if saved:
                user,identity,end=saved
                item=(user,identity,time.monotonic()+max(0,end-time.time()),None)
                if len(SESSIONS)>=256:SESSIONS.pop(next(iter(SESSIONS)))
                SESSIONS[token]=item
        if item:
            user,identity,end,_=item
            row=users.get(user)
            if end>time.monotonic() and row and row.get('enabled') and fingerprint(row)==identity:
                return user,row
            SESSIONS.pop(token,None)
            forget(token)
    return None

def host_token(h):
    with LOCK:
        item=SESSIONS.get(cookies(h).get(COOKIE,''))
        return item[3] if item and item[2]>time.monotonic() else None

def revoke(h):
    with LOCK:
        token=cookies(h).get(COOKIE,'');SESSIONS.pop(token,None);forget(token)
def revoke_user(user):
    with LOCK:
        for token,item in list(SESSIONS.items()):
            if item[0]==user:SESSIONS.pop(token,None)
        rows=persisted();kept={k:v for k,v in rows.items() if v[0]!=user}
        if kept!=rows:db.save(STORE,kept)
def headers(h,token='',remember=False):
    age=f'; Max-Age={REMEMBER_AGE}' if token and remember else '; Max-Age=0' if not token else ''
    h.send_header('Set-Cookie',f'{COOKIE}={token}; Path=/; Secure; HttpOnly; SameSite=Strict'+age)
    h.send_header('Set-Cookie',f'{BROWSER}=1; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=31536000')
