"""Local AI event thumbnails and names. No application endpoint returns embeddings."""
import contextlib
import fcntl
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import time

import credentials as db
from . import state,data_store

KEY=re.compile(r'[a-f0-9]{32}')
PLATE=re.compile(r'(?=[A-Z0-9]*[0-9])[A-Z0-9]{4,8}')
ANIMALS=frozenset('bird cat dog horse sheep cow elephant bear zebra giraffe'.split())
WINDOW=48*3600
MAX_IMAGES=750
MAX_JPEG=65000
_SCHEMA="""
CREATE TABLE IF NOT EXISTS crops(id text primary key, kind text not null, captured real not null,
  image blob not null, vector text, plate text, match_name text);
CREATE INDEX IF NOT EXISTS crops_captured ON crops(captured);
CREATE TABLE IF NOT EXISTS plates(code text primary key, name text not null, note text not null default '');
CREATE TABLE IF NOT EXISTS profiles(name text primary key, image blob, note text not null default '');
CREATE TABLE IF NOT EXISTS face_links(id text primary key, name text not null, added real not null);
CREATE TABLE IF NOT EXISTS enrichment_jobs(
  id text primary key, camera text not null, volume text not null, captured real not null,
  kind text not null, box text not null, next_try real not null, deadline real not null,
  status text not null default 'pending');
CREATE INDEX IF NOT EXISTS enrichment_ready ON enrichment_jobs(status,next_try);
CREATE INDEX IF NOT EXISTS enrichment_time ON enrichment_jobs(camera,volume,captured);
CREATE TABLE IF NOT EXISTS enrichment_results(
  job_id text primary key, camera text not null, volume text not null,
  captured real not null, data text not null);
CREATE INDEX IF NOT EXISTS enrichment_result_time ON enrichment_results(camera,volume,captured);
CREATE TABLE IF NOT EXISTS enrichment_reanalysis(job_id text primary key, requested real not null, focus real);
CREATE TABLE IF NOT EXISTS enrichment_generation(job_id text primary key, token text not null);
CREATE TABLE IF NOT EXISTS event_tombstones(
  camera text not null, volume text not null, event_id text not null, kind text not null,
  captured real not null, deleted real not null, primary key(camera,volume,event_id,kind));
CREATE INDEX IF NOT EXISTS event_tombstones_time ON event_tombstones(camera,volume,captured);
"""


def clean_plate(text):
    if not isinstance(text,str) or len(text)>24:return ''
    code=re.sub(r'[\s-]+','',text).upper()
    return code if PLATE.fullmatch(code) else ''


def valid_id(value):
    return isinstance(value,str) and bool(KEY.fullmatch(value))


def checked_name(value):
    from .recognition import valid_name
    if not valid_name(value):raise state.Error('Enter a name of up to 64 characters.')
    return value


def checked_note(value):
    if not isinstance(value,str) or len(value)>240 or not all(c.isprintable() for c in value):
        raise state.Error('Use a description up to 240 characters.')
    return value.strip()


@contextlib.contextmanager
def index(create=True,timeout=2):
    with data_store.lock():
        path=data_store.database_path('recognition-index.sqlite3')
        flags=os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK
        try:fd=os.open(path,flags|(os.O_CREAT if create else 0),0o600)
        except FileNotFoundError:
            if create:raise
            yield None;return
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_uid!=os.getuid():
                raise state.Error('Recognition database must be private to the recorder service.')
        finally:os.close(fd)
        c=sqlite3.connect(path,timeout=timeout)
        try:
            c.execute('pragma secure_delete=on')
            c.executescript(_SCHEMA)
            with c:yield c
        finally:c.close()


def deleted_at(c,camera,volume,ident,kind):
    row=c.execute("select captured from event_tombstones where camera=? and volume=? and event_id=? and kind=?",
                  (camera,volume,ident,kind)).fetchone()
    return row[0] if row else None


def deleted_events(camera,volume,begin,end):
    """Small metadata tombstones, retained while immutable event history may exist."""
    with index(False) as c:
        if c is None:return []
        return [dict(camera=camera,volume=volume,id=ident,kind=kind)
                for ident,kind in c.execute(
                    "select event_id,kind from event_tombstones where camera=? and volume=? and captured>=? and captured<?",
                    (camera,volume,begin-.005,end+.005))]


def vector_ok(v):
    return isinstance(v,list) and len(v)==128 and all(type(x) in (int,float) and math.isfinite(x) for x in v) and .1<=sum(x*x for x in v)<=2


def store_crop(c,kind,event,crop,vector,at):
    if kind not in ('face','license_plate') or not crop or len(crop)>MAX_JPEG:return ''
    if vector is not None and not vector_ok(vector):return ''
    eid=secrets.token_hex(16)
    c.execute('insert into crops values(?,?,?,?,?,?,?)',
              (eid,kind,at,crop,json.dumps(vector) if vector is not None else None,
               clean_plate(event.get('plate')),event.get('face_name') or ''))
    c.execute('delete from crops where captured<?',(time.time()-WINDOW,))
    c.execute('delete from crops where id in (select id from crops order by captured desc limit -1 offset ?)',(MAX_IMAGES,))
    return eid


def snapshot(kind,event,crop,vector,at):
    with index() as c:
        return store_crop(c,kind,event,crop,vector,at)


def crop_image(frame,box,cv,face=False):
    h,w=frame.shape[:2]
    y,x,Y,X=[max(0,min(n,round(v*n))) for v,n in zip(box,(h,w,h,w))]
    if face:
        bw,bh=X-x,Y-y
        cut=frame[max(0,y-max(3,round(.30*bh))):min(h,Y+max(3,round(.15*bh))),
                  max(0,x-max(3,round(.20*bw))):min(w,X+max(3,round(.20*bw)))]
    else:
        pad=max(3,round(max(Y-y,X-x)*.12))
        cut=frame[max(0,y-pad):min(h,Y+pad),max(0,x-pad):min(w,X+pad)]
    if not cut.size:return b''
    hh,ww=cut.shape[:2]
    size=512 if face else 256
    if max(hh,ww)>size:
        scale=size/max(hh,ww);cut=cv.resize(cut,(max(1,round(ww*scale)),max(1,round(hh*scale))),interpolation=cv.INTER_AREA)
    for quality in ((88,82,75,65) if face else (79,65)):
        ok,b=cv.imencode('.jpg',cut,[cv.IMWRITE_JPEG_QUALITY,quality])
        if ok and len(b)<=MAX_JPEG:return b.tobytes()
    return b''


def prune():
    with index(False) as c:
        if c is not None:c.execute('delete from crops where captured<?',(time.time()-WINDOW,))


def public_index():
    empty=({}, {}, {}, {})
    with index(False) as c:
        if c is None:return empty
        plates={k:(n,note) for k,n,note in c.execute('select code,name,note from plates')}
        links=dict(c.execute('select id,name from face_links'))
        crops={k:(bool(v),n) for k,v,n in c.execute('select id,vector is not null,match_name from crops where captured>=?',(time.time()-WINDOW,))}
        profiles={name:(note,bool(img)) for name,note,img in c.execute('select name,note,image is not null from profiles')}
    return plates,links,crops,profiles


def photos(eid,profile=''):
    if eid and not valid_id(eid):return b''
    with index(False) as c:
        if c is None:return b''
        if eid:
            r=c.execute('select image from crops where id=? and captured>=?',(eid,time.time()-WINDOW)).fetchone()
        elif profile and len(profile)<=64:
            r=c.execute('select image from profiles where name=?',(profile,)).fetchone()
        else:return b''
        return r[0] if r and r[0] else b''


@contextlib.contextmanager
def face_write():
    from .recognition import GALLERY,read_gallery
    fd=os.open(db.ROOT/'.face-library.lock',os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        rows=read_gallery()
        yield rows
        state.atomic(db.ROOT/GALLERY,json.dumps(rows,ensure_ascii=False).encode())


def library():
    from .recognition import read_gallery
    plates,links,crops,profiles=public_index()
    recent=[]
    with index(False) as c:
        if c is not None:
            for ident,cam,volume,at,raw in c.execute("select job_id,camera,volume,captured,data from enrichment_results where captured>=? order by captured desc limit 500",(time.time()-WINDOW,)):
                try:d=json.loads(raw)
                except (ValueError,TypeError):continue
                eid=d.get('recognition_id')
                if d.get('label')=='face' and eid in crops and not crops[eid][1] and eid not in links:
                    recent.append(dict(id=eid,event_id=ident,camera=cam,volume=volume,at=at,sample_at=d.get('sample_at',at),quality=d.get('portrait_quality')))
                    if len(recent)>=80:break
    return dict(unknown_faces=recent,plates=[dict(code=k,name=v,note=note) for k,(v,note) in sorted(plates.items())],
                faces=[dict(name=n,samples=len(v),note=profiles.get(n,('',False))[0],
                            portrait=profiles.get(n,('',False))[1]) for n,v in sorted(read_gallery().items())])


def change(data):
    action=data.get('action')
    if action in ('plate','remove-plate'):
        plate=clean_plate(data.get('plate'))
        if not plate:raise state.Error('Enter a valid plate number.')
        with index() as c:
            if action=='remove-plate':c.execute('delete from plates where code=?',(plate,))
            else:
                name=checked_name(data.get('name'));note=checked_note(data.get('note',''))
                if c.execute('select count(*) from plates').fetchone()[0]>=5000 and not c.execute('select 1 from plates where code=?',(plate,)).fetchone():
                    raise state.Error('The plate library is full.')
                c.execute('insert into plates values(?,?,?) on conflict(code) do update set name=excluded.name,note=excluded.note',(plate,name,note))
        return {'ok':True}
    if action not in ('face','rename-face','remove-face'):raise state.Error('Unknown recognition operation.')
    name=checked_name(data.get('name'))
    with index() as c:
        c.execute('begin immediate')
        with face_write() as rows:
            if action=='face':
                eid=data.get('id')
                if not valid_id(eid) or data.get('consent') is not True:raise state.Error('Confirm permission and choose a recent face event.')
                if c.execute('select 1 from face_links where id=?',(eid,)).fetchone():raise state.Error('This face event is already named.')
                r=c.execute("select image,vector from crops where id=? and kind='face' and vector is not null and captured>=?",(eid,time.time()-WINDOW)).fetchone()
                if not r:raise state.Error('No current sample is available. Use a newer face event.')
                vector=json.loads(r[1])
                if not vector_ok(vector):raise state.Error('Invalid face sample.')
                from .recognition import MAX_PROFILES
                if len(rows)>=MAX_PROFILES and name not in rows:raise state.Error('The face library is full.')
                examples=rows.setdefault(name,[])
                if vector not in examples:
                    if len(examples)>=5:raise state.Error('This face already has five samples.')
                    examples.append(vector)
                note=checked_note(data.get('note',''))
                c.execute('insert into profiles values(?,?,?) on conflict(name) do update set image=coalesce(profiles.image,excluded.image),note=case when length(excluded.note)=0 then profiles.note else excluded.note end',(name,r[0],note))
                c.execute('insert into face_links values(?,?,?)',(eid,name,time.time()))
                c.execute('delete from face_links where id in (select id from face_links order by added desc limit -1 offset 10000)')
                c.execute('update crops set vector=null,match_name=? where id=?',(name,eid))
            elif action=='rename-face':
                old=checked_name(data.get('old'));note=checked_note(data.get('note',''))
                if old not in rows:raise state.Error('Face profile not found.')
                if old!=name and name in rows:raise state.Error('That face name is already in use.')
                rows[name]=rows.pop(old)
                c.execute('update profiles set name=?,note=? where name=?',(name,note,old))
                c.execute('insert or ignore into profiles(name,note) values(?,?)',(name,note))
                c.execute('update face_links set name=? where name=?',(name,old))
                c.execute('update crops set match_name=? where match_name=?',(name,old))
            else:
                rows.pop(name,None)
                c.execute('delete from profiles where name=?',(name,))
                c.execute('delete from crops where match_name=?',(name,))
    return {'ok':True}
