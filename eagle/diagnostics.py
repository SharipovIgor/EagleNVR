"""Bounded, structured recorder diagnostics. Never log credentials or raw URLs."""
import contextlib, datetime, ipaddress, json, os, re, socket, sqlite3, time
from pathlib import Path
import credentials as db
from . import data_store

DEFAULT=dict(days=30, enabled=False, host='', port=514)
def settings():
    return DEFAULT | db.read('diagnostics.json',{})
def configure(data):
    cfg={k:data.get(k,v) for k,v in settings().items() if k in DEFAULT}
    if type(cfg['days']) is not int or not 1<=cfg['days']<=365:raise ValueError('Retention must be 1–365 days.')
    if type(cfg['enabled']) is not bool or type(cfg['port']) is not int or not 1<=cfg['port']<=65535:raise ValueError('Invalid syslog settings.')
    if not isinstance(cfg['host'],str):raise ValueError('Enter a collector IP address.')
    if cfg['host']:
        address=ipaddress.ip_address(cfg['host'])
        if address.is_unspecified or address.is_multicast:raise ValueError('Use a unicast collector IP.')
    if cfg['enabled'] and not cfg['host']:raise ValueError('Enter the syslog collector IP address.')
    db.save('diagnostics.json',cfg)
    with connection() as con:prune(con,cfg)
    return cfg
@contextlib.contextmanager
def connection():
    with data_store.lock():
        # Database is not published by any web route.
        path=data_store.database_path('diagnostics.sqlite')
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600);os.close(fd)
        with contextlib.closing(sqlite3.connect(path,timeout=3)) as con:
            con.execute('PRAGMA journal_mode=WAL')
            con.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, at REAL, level TEXT, source TEXT, event TEXT, detail TEXT)')
            con.execute('CREATE INDEX IF NOT EXISTS events_at ON events(at)')
            con.execute('CREATE TABLE IF NOT EXISTS housekeeping(key TEXT PRIMARY KEY, at REAL)')
            with con:yield con

def prune(con,cfg):
    con.execute('DELETE FROM events WHERE at<?',(time.time()-cfg['days']*86400,))
    # Bound disk usage even during storms.
    con.execute('DELETE FROM events WHERE id < (SELECT max(id)-200000 FROM events)')
    # Remove orphan user UI metadata alongside original diagnostic retention.
    # These tables are optional before the first alert route is used.
    names = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('alert_receipts','alert_dismissals')")}
    for table in ('alert_receipts','alert_dismissals'):
        if table in names:
            con.execute(f"""DELETE FROM {table} WHERE NOT EXISTS
                         (SELECT 1 FROM events e WHERE e.id={table}.event_id AND e.at={table}.event_at)""")
    con.execute("INSERT OR REPLACE INTO housekeeping VALUES('prune',?)",(time.time(),))
def log(source,event,detail='',level='info'):
    """Call only with curated, non-secret messages; failures must not stop recording."""
    source=str(source)[:80]; event=str(event)[:80];detail=' '.join(str(detail).split())[:240]
    try:
        channel=re.match(r'^(cam[1-9][0-9]*)(?:_|$)',source)
        if channel and channel[1] in db.read('eagle.json',{}).get('paused',[]):return
        cfg=settings(); now=time.time()
        with connection() as con:
            con.execute('INSERT INTO events(at,level,source,event,detail) VALUES(?,?,?,?,?)',(now,level,source,event,detail))
            last=con.execute("SELECT at FROM housekeeping WHERE key='prune'").fetchone()
            if not last or now-last[0]>=300:prune(con,cfg)
        if cfg['enabled']:
            target=ipaddress.ip_address(cfg['host'])
            stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
            pri=12 if level=='warning' else 11 if level=='error' else 14
            body=f'<{pri}>1 {stamp} {socket.gethostname()} eagle-nvr - {event.replace(" ","_")} - {source}: {detail}'
            with socket.socket(socket.AF_INET6 if target.version==6 else socket.AF_INET,socket.SOCK_DGRAM) as sock:
                sock.settimeout(.1)
                sock.sendto(body.encode('utf-8'),(str(target),cfg['port']))
    except Exception:pass
# Classification is derived from curated event codes, never from user text.
# Existing rows need no database migration; categories partition all records.
CATEGORY_SQL = """CASE
    WHEN event IN ('ai_detection','motion_detected','alarm_rule','lens_obstructed','lens_restored','lens_recovered')
         OR event GLOB 'recognition_*' OR event GLOB 'archive_recognition_*'
         OR event GLOB 'semantic_*' THEN 'ai'
    WHEN event GLOB 'stream_*' OR event GLOB 'signal_*'
         OR event GLOB 'network_*' OR event GLOB 'dhcp_*' OR event GLOB 'dns_*'
         OR event GLOB 'ntp_*' OR event IN ('native_rtsp_fallback','connected','disconnected','connection_failed')
         OR source IN ('network','dns','dhcp','ntp') THEN 'network'
    ELSE 'system' END"""
LOG_CATEGORIES = ('all','system','network','ai')
def _recent(source,level,limit,category,with_total=False):
    if category not in LOG_CATEGORIES:raise ValueError('Invalid log category.')
    cfg=settings();now=time.time()
    clauses=['at>=?']; values=[now-cfg['days']*86400]
    if source:clauses.append('source=?');values.append(source)
    if level:clauses.append('level=?');values.append(level)
    if category!='all':clauses.append('('+CATEGORY_SQL+')=?');values.append(category)
    where=' WHERE '+' AND '.join(clauses)
    with connection() as con:
        last=con.execute("SELECT at FROM housekeeping WHERE key='prune'").fetchone()
        if not last or now-last[0]>=300:prune(con,cfg)
        if with_total:
            if not con.in_transaction:con.execute('BEGIN')
            total=int(con.execute('SELECT count(*) FROM events'+where,values).fetchone()[0])
        rows=con.execute('SELECT at,level,source,event,detail,'+CATEGORY_SQL+' AS category FROM events'+where+' ORDER BY id DESC LIMIT ?',(*values,min(1000,max(1,limit)))).fetchall()
        events=[dict(zip(('at','level','source','event','detail','category'),row)) for row in rows]
        return dict(events=events,total=total) if with_total else events

def recent(source='',level='',limit=250,category='all'):
    return _recent(source,level,limit,category)

def recent_page(source='',level='',limit=250,category='all'):
    if type(limit) is not int or not 1 <= limit <= 1000:raise ValueError('Invalid log limit.')
    return _recent(source,level,limit,category,True)

def resources():
    fields={}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            k,v=line.split(':',1)
            if k in ('MemTotal','MemAvailable','SwapTotal','SwapFree'):fields[k]=int(v.split()[0])*1024
    except OSError:pass
    load=os.getloadavg()
    groups={}
    for p in Path('/proc').iterdir():
        if not p.name.isdigit():continue
        try:
            if (p/'cwd').resolve()!=db.ROOT.resolve():continue
            args=(p/'cmdline').read_bytes().split(b'\0')
            if not args:continue
            exe=Path(os.fsdecode(args[0])).name
            label=next((v for marker,v in [(b'bridge.py','Camera bridges'),(b'eagle.ai','AI worker'),(b'eagle.deferred','Archive recognition'),(b'web.py','Web service'),(b'eaglectl.py','Recorder controller')] if marker in args),None)
            if not label and exe in ('ffmpeg','ffprobe','mediamtx'):label=exe
            if not label:continue
            rss=int((p/'statm').read_text().split()[1])*os.sysconf('SC_PAGE_SIZE')
            g=groups.setdefault(label,dict(name=label,processes=0,rss=0));g['processes']+=1;g['rss']+=rss
        except (OSError,ValueError,IndexError):pass
    return dict(cores=os.cpu_count(),load=load,mem=fields,processes=list(groups.values()))
