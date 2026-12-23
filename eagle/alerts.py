"""Per-user read receipts for actionable local diagnostic events.

Alert readings never acknowledge shared IVS alarms, modify log entries or send
notifications. Match diagnostics' event id AND timestamp to resist rowid reuse.
"""
import math
import time

from . import diagnostics, state

ALERT_EVENTS = (
    'signal_lost',
    'lens_obstructed',
    'recording_storage_error',
    'event_storage_unavailable',
    'watchdog_restart',
    'archive_worker_start_failed',
    'ai_backend_fallback',
    'storage_smart_warning',
    'storage_smart_failed',
    'alarm_rule',
)
MAX_LIST = 250
_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS alert_receipts (
        username TEXT NOT NULL, event_id INTEGER NOT NULL, event_at REAL NOT NULL,
        read_at REAL NOT NULL, PRIMARY KEY(username,event_id,event_at)
    )""",
    "CREATE INDEX IF NOT EXISTS alert_receipts_event ON alert_receipts(event_id,event_at)",
    """CREATE TABLE IF NOT EXISTS alert_dismissals (
        username TEXT NOT NULL, event_id INTEGER NOT NULL, event_at REAL NOT NULL,
        dismissed_at REAL NOT NULL, PRIMARY KEY(username,event_id,event_at)
    )""",
    "CREATE INDEX IF NOT EXISTS alert_dismissals_event ON alert_dismissals(event_id,event_at)",
    """CREATE TABLE IF NOT EXISTS alert_preferences (
        username TEXT NOT NULL, event TEXT NOT NULL, source TEXT NOT NULL,
        PRIMARY KEY(username,event,source)
    )""",
    "CREATE INDEX IF NOT EXISTS events_alert_kind_at ON events(event,at,id)",
)
_EVENT_FILTER = 'e.event IN (' + ','.join('?' for _ in ALERT_EVENTS) + ') AND e.at>=?'
_VISIBLE = _EVENT_FILTER + """ AND NOT EXISTS (
    SELECT 1 FROM alert_dismissals d
    WHERE d.username=? AND d.event_id=e.id AND d.event_at=e.at
)"""
_FILTERED_VISIBLE = _VISIBLE + """ AND NOT EXISTS (
    SELECT 1 FROM alert_preferences p
    WHERE p.username=? AND p.event=e.event AND (p.source='' OR p.source=e.source)
)"""
_UNREAD = _FILTERED_VISIBLE + """ AND NOT EXISTS (
    SELECT 1 FROM alert_receipts r
    WHERE r.username=? AND r.event_id=e.id AND r.event_at=e.at
)"""


def _user(user):
    # Caller supplies the authenticated account, never the request body's username.
    if (not isinstance(user, str) or not user or len(user) > 120 or
            user.strip() != user or not all(ch.isprintable() for ch in user)):
        raise state.Error('Invalid alert account.')
    return user


def _target(ident, at):
    if (type(ident) is not int or not 1 <= ident <= (2**53 - 1) or
            type(at) not in (float, int) or not math.isfinite(at) or not 0 < at < 5e9):
        raise state.Error('Choose a valid alert.')


def _schema(con):
    for sql in _SCHEMA:
        con.execute(sql)


def _maintenance(con, now, cfg, cutoff):
    # Diagnostic retention and the receipt sweep are throttled. An event's pair
    # may disappear from either age retention or the diagnostic history cap.
    last = con.execute("SELECT at FROM housekeeping WHERE key='prune'").fetchone()
    if not last or now-last[0] >= 300:
        diagnostics.prune(con, cfg)
    last = con.execute("SELECT at FROM housekeeping WHERE key='alert_receipts_prune'").fetchone()
    if not last or now-last[0] >= 300:
        con.execute("""DELETE FROM alert_receipts WHERE event_at<?
                    OR NOT EXISTS (SELECT 1 FROM events e
                    WHERE e.id=alert_receipts.event_id AND e.at=alert_receipts.event_at)""",
                    (cutoff,))
        con.execute("""DELETE FROM alert_dismissals WHERE event_at<?
                    OR NOT EXISTS (SELECT 1 FROM events e
                    WHERE e.id=alert_dismissals.event_id AND e.at=alert_dismissals.event_at)""",
                    (cutoff,))
        con.execute("INSERT OR REPLACE INTO housekeeping VALUES('alert_receipts_prune',?)", (now,))


def _count(con, user, cutoff):
    return int(con.execute('SELECT count(*) FROM events e WHERE ' + _UNREAD,
                           (*ALERT_EVENTS, cutoff, user, user, user)).fetchone()[0])


def unread(user, limit=100):
    """Total unread count plus a bounded newest-first list for this account only."""
    user = _user(user)
    if type(limit) is not int or not 1 <= limit <= MAX_LIST:
        raise state.Error('Invalid alert list limit.')
    cfg, now = diagnostics.settings(), time.time()
    cutoff = now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con)
        _maintenance(con, now, cfg, cutoff)
        # A consistent read snapshot for today's count and rows. Maintenance may
        # already have opened a transaction.
        if not con.in_transaction:
            con.execute('BEGIN')
        count = _count(con, user, cutoff)
        rows = con.execute("""SELECT e.id,e.at,e.level,e.source,e.event,e.detail
                            FROM events e WHERE """ + _UNREAD +
                           ' ORDER BY e.at DESC,e.id DESC LIMIT ?',
                           (*ALERT_EVENTS, cutoff, user, user, user, limit)).fetchall()
    keys = ('id','at','level','source','event','detail')
    return dict(unread=count, alerts=[dict(zip(keys,row)) for row in rows])


def mark_read(user, ident, at):
    """Read a single retained alert, idempotent; reject stale IDs/reused rows."""
    user = _user(user)
    _target(ident, at)
    cfg, now = diagnostics.settings(), time.time()
    cutoff = now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con)
        con.execute('BEGIN IMMEDIATE')
        _maintenance(con, now, cfg, cutoff)
        row = con.execute('SELECT 1 FROM events e WHERE e.id=? AND e.at=? AND ' + _EVENT_FILTER,
                          (ident, at, *ALERT_EVENTS, cutoff)).fetchone()
        if row is None:
            raise state.Error('This alert is no longer available. Refresh the list.')
        con.execute('INSERT OR IGNORE INTO alert_receipts VALUES(?,?,?,?)',
                    (user, ident, at, now))
        remaining = _count(con, user, cutoff)
    return dict(ok=True, unread=remaining)


def history(user, limit=10):
    """Retained actionable history for this account, excluding its dismissals."""
    user = _user(user)
    if type(limit) is not int or not 1 <= limit <= MAX_LIST:
        raise state.Error('Invalid alert history limit.')
    cfg, now = diagnostics.settings(), time.time()
    cutoff = now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con)
        _maintenance(con, now, cfg, cutoff)
        if not con.in_transaction:
            con.execute('BEGIN')
        total = int(con.execute('SELECT count(*) FROM events e WHERE ' + _FILTERED_VISIBLE,
                                (*ALERT_EVENTS, cutoff, user, user)).fetchone()[0])
        count = _count(con, user, cutoff)
        rows = con.execute("""SELECT e.id,e.at,e.level,e.source,e.event,e.detail,
                              EXISTS(SELECT 1 FROM alert_receipts r
                                WHERE r.username=? AND r.event_id=e.id AND r.event_at=e.at)
                              FROM events e WHERE """ + _FILTERED_VISIBLE +
                           ' ORDER BY e.at DESC,e.id DESC LIMIT ?',
                           (user, *ALERT_EVENTS, cutoff, user, user, limit)).fetchall()
    keys = ('id','at','level','source','event','detail')
    return dict(total=total, unread=count,
                alerts=[{**dict(zip(keys,row[:6])), 'read': bool(row[6])} for row in rows])


def dismiss(user, ident, at):
    """Hide one exact retained alert for this account, without modifying its event."""
    user = _user(user)
    _target(ident, at)
    cfg, now = diagnostics.settings(), time.time()
    cutoff = now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con)
        con.execute('BEGIN IMMEDIATE')
        _maintenance(con, now, cfg, cutoff)
        row = con.execute('SELECT 1 FROM events e WHERE e.id=? AND e.at=? AND ' + _EVENT_FILTER,
                          (ident, at, *ALERT_EVENTS, cutoff)).fetchone()
        if row is None:
            raise state.Error('This alert is no longer available. Refresh the list.')
        con.execute('INSERT OR IGNORE INTO alert_dismissals VALUES(?,?,?,?)',
                    (user, ident, at, now))
        remaining = _count(con, user, cutoff)
    return dict(ok=True, unread=remaining)

def dismiss_all(user):
    """Dismiss every retained alert for this account in one transaction.

    The source diagnostic events and other accounts remain untouched. New rows
    arriving after this transaction are still visible.
    """
    user = _user(user)
    cfg, now = diagnostics.settings(), time.time()
    cutoff = now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con)
        con.execute('BEGIN IMMEDIATE')
        result = con.execute('INSERT OR IGNORE INTO alert_dismissals(username,event_id,event_at,dismissed_at) '
                             'SELECT ?, e.id, e.at, ? FROM events e WHERE ' + _VISIBLE,
                             (user, now, *ALERT_EVENTS, cutoff, user))
        cleared = result.rowcount
        remaining = _count(con, user, cutoff)
    return dict(ok=True, cleared=cleared, unread=remaining)

# Keep independent rule alarms separate; system repeats are grouped by source/code.
_GROUP_KEY = "CASE WHEN e.event='alarm_rule' THEN e.id ELSE 0 END"
_EVENT_LABELS = dict(zip(ALERT_EVENTS, (
    'Signal lost', 'Lens obstructed', 'Recording storage error',
    'Event storage unavailable', 'Watchdog restart', 'Archive worker failed',
    'AI backend fallback', 'Disk SMART warning', 'Disk SMART failure', 'Rule alarm',
)))


def _preferences_result(con, user):
    rows=con.execute("SELECT event,source FROM alert_preferences WHERE username=?", (user,)).fetchall()
    disabled={event for event,source in rows if not source}
    return dict(types=[dict(event=code,label=_EVENT_LABELS[code],enabled=code not in disabled) for code in ALERT_EVENTS],
                muted_signal_cameras=sorted(source for event,source in rows if event=='signal_lost' and source and source in state.cameras()))


def preferences(user):
    user=_user(user)
    with diagnostics.connection() as con:
        _schema(con)
        return _preferences_result(con,user)


def set_preferences(user, disabled, muted):
    user=_user(user)
    for values,allowed in ((disabled,set(ALERT_EVENTS)),(muted,set(state.cameras()))):
        if not isinstance(values,list) or any(not isinstance(v,str) or v not in allowed for v in values) or len(set(values))!=len(values):
            raise state.Error('Invalid alert preference.')
    with diagnostics.connection() as con:
        _schema(con)
        con.execute('BEGIN IMMEDIATE')
        con.execute("DELETE FROM alert_preferences WHERE username=?", (user,))
        con.executemany("INSERT INTO alert_preferences VALUES(?,?,?)", [(user,e,'') for e in disabled]+[(user,'signal_lost',cam) for cam in muted])
        return _preferences_result(con,user)


def _scope(user, cutoff, unread_only):
    return (_UNREAD, (*ALERT_EVENTS,cutoff,user,user,user)) if unread_only else (_FILTERED_VISIBLE,(*ALERT_EVENTS,cutoff,user,user))


def _group_count(con,user,cutoff):
    where,args=_scope(user,cutoff,True)
    return con.execute("SELECT count(*) FROM (SELECT 1 FROM events e WHERE "+where+" GROUP BY e.source,e.event,"+_GROUP_KEY+")",args).fetchone()[0]


def groups(user, limit=100, unread_only=True):
    user=_user(user)
    if type(limit) is not int or not 1<=limit<=MAX_LIST or type(unread_only) is not bool:
        raise state.Error('Invalid alert group limit.')
    cfg,now=diagnostics.settings(),time.time()
    cutoff=now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con);_maintenance(con,now,cfg,cutoff)
        if not con.in_transaction:con.execute('BEGIN')
        where,args=_scope(user,cutoff,unread_only)
        partition="PARTITION BY e.source,e.event,"+_GROUP_KEY
        sql="""WITH grouped AS (
          SELECT e.id,e.at,e.level,e.source,e.event,e.detail,
          COUNT(*) OVER ("""+partition+""") AS occurrences,
          MIN(e.at) OVER ("""+partition+""") AS first_at,
          ROW_NUMBER() OVER ("""+partition+""" ORDER BY e.at DESC,e.id DESC) AS pos
          FROM events e WHERE """+where+""")
          SELECT id,at,level,source,event,detail,occurrences,first_at,COUNT(*) OVER () AS total,SUM(occurrences) OVER () AS event_total
          FROM grouped WHERE pos=1 ORDER BY at DESC,id DESC LIMIT ?"""
        rows=con.execute(sql,(*args,limit)).fetchall()
        count=_group_count(con,user,cutoff) if not unread_only else (rows[0][-2] if rows else 0)
    keys=('id','at','level','source','event','detail','occurrences','first_at')
    return dict(unread=count,total=rows[0][-2] if rows else 0,event_total=rows[0][-1] if rows else 0,alerts=[dict(zip(keys,row[:8])) for row in rows])


def _anchor(con, ident, at, cutoff):
    _target(ident,at)
    row=con.execute('SELECT e.source,e.event FROM events e WHERE e.id=? AND e.at=? AND '+_EVENT_FILTER,(ident,at,*ALERT_EVENTS,cutoff)).fetchone()
    if row is None:raise state.Error('This alert is no longer available. Refresh the list.')
    return row


def _group_target(source,event,ident,at):
    where=" AND e.source=? AND e.event=? AND (e.at<? OR (e.at=? AND e.id<=?))"
    args=(source,event,at,at,ident)
    if event=='alarm_rule':where+=" AND e.id=?";args=(*args,ident)
    return where,args


def entries(user, ident, at, limit=50, offset=0, unread_only=False):
    user=_user(user)
    if type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or not 0<=offset<=200001 or type(unread_only) is not bool:
        raise state.Error('Invalid alert group page.')
    cfg,now=diagnostics.settings(),time.time()
    cutoff=now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con);_maintenance(con,now,cfg,cutoff)
        source,event=_anchor(con,ident,at,cutoff)
        where,args=_scope(user,cutoff,unread_only);extra,params=_group_target(source,event,ident,at)
        rows=con.execute("SELECT e.id,e.at,e.level,e.source,e.event,e.detail FROM events e WHERE "+where+extra+" ORDER BY e.at DESC,e.id DESC LIMIT ? OFFSET ?",(*args,*params,limit+1,offset)).fetchall()
    keys=('id','at','level','source','event','detail')
    return dict(entries=[dict(zip(keys,row)) for row in rows[:limit]],more=len(rows)>limit)


def mark_group_read(user, ident, at):
    user=_user(user)
    cfg,now=diagnostics.settings(),time.time()
    cutoff=now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con);con.execute('BEGIN IMMEDIATE');_maintenance(con,now,cfg,cutoff)
        source,event=_anchor(con,ident,at,cutoff)
        where,args=_scope(user,cutoff,True);extra,params=_group_target(source,event,ident,at)
        con.execute("INSERT OR IGNORE INTO alert_receipts(username,event_id,event_at,read_at) SELECT ?,e.id,e.at,? FROM events e WHERE "+where+extra,(user,now,*args,*params))
        remaining=_group_count(con,user,cutoff)
    return dict(ok=True,unread=remaining)

def dismiss_group(user, ident, at):
    """Dismiss only the selected group up to its displayed newest event."""
    user=_user(user)
    cfg,now=diagnostics.settings(),time.time()
    cutoff=now-cfg['days']*86400
    with diagnostics.connection() as con:
        _schema(con);con.execute('BEGIN IMMEDIATE');_maintenance(con,now,cfg,cutoff)
        source,event=_anchor(con,ident,at,cutoff)
        where,args=_scope(user,cutoff,False);extra,params=_group_target(source,event,ident,at)
        result=con.execute("INSERT OR IGNORE INTO alert_dismissals(username,event_id,event_at,dismissed_at) SELECT ?,e.id,e.at,? FROM events e WHERE "+where+extra,(user,now,*args,*params))
        remaining=_group_count(con,user,cutoff)
    return dict(ok=True,unread=remaining,cleared=result.rowcount)

def system_history(limit=50, offset=0):
    """Unfiltered diagnostic history for the Alarm/System Alerts table.
    Unlike personal notifications, recovery messages and dismissed alerts remain.
    """
    if type(limit) is not int or not 1<=limit<=100 or type(offset) is not int or not 0<=offset<=200001:
        raise state.Error('Invalid system alert history page.')
    cfg,now=diagnostics.settings(),time.time()
    cutoff=now-cfg['days']*86400
    where="""at>=? AND (event GLOB 'signal_*' OR event GLOB 'lens_*' OR event GLOB 'storage_smart_*'
    OR event IN ('recording_storage_error','event_storage_unavailable','watchdog_restart','archive_worker_start_failed','ai_backend_fallback'))"""
    with diagnostics.connection() as con:
        _schema(con);_maintenance(con,now,cfg,cutoff)
        if not con.in_transaction:con.execute('BEGIN')
        total=con.execute('SELECT COUNT(*) FROM events WHERE '+where,(cutoff,)).fetchone()[0]
        rows=con.execute('SELECT id,at,level,source,event,detail FROM events WHERE '+where+
                         ' ORDER BY at DESC,id DESC LIMIT ? OFFSET ?',(cutoff,limit,offset)).fetchall()
    keys=('id','at','level','source','event','detail')
    return dict(total=total,alerts=[dict(zip(keys,row)) for row in rows])
