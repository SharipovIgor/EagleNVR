"""Bounded local IVS rules. Consumes existing object tracks; never opens video or sends mail/webhooks."""
import contextlib
import json
import math
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass

import credentials as db
from . import diagnostics, state

CONFIG = 'eagle-alarms.json'
KINDS = ('line', 'enter', 'exit', 'dwell')
CLASSES = ('person', 'car', 'truck', 'bus', 'bicycle', 'motorcycle', 'pet')
DIRECTIONS = ('both', 'negative_to_positive', 'positive_to_negative')
ID = re.compile(r'[a-z0-9_-]{1,40}', re.ASCII)
ALARM_ID = re.compile(r'[a-f0-9]{32}', re.ASCII)
ALL_DAY = ('1' * 24,) * 7
MAX_RULES = 64
MAX_PER_CAMERA = 16
MAX_TRACKS = 128
MAX_COOLDOWNS = 8192
MAX_GAP = 5.0  # Do not infer an unseen crossing between sparse idle refreshes.
MARGIN = .006  # A narrow dead-band suppresses boundary jitter.
DEFAULT = {'armed': False, 'rules': []}
_FIELDS = {'id', 'name', 'camera', 'enabled', 'kind', 'classes', 'points', 'direction',
           'confidence', 'min_area', 'cooldown', 'dwell', 'schedule', 'browser_sound'}
_SCHEMA = """
CREATE TABLE IF NOT EXISTS rule_alarms (
    id TEXT PRIMARY KEY, at REAL NOT NULL, camera TEXT NOT NULL,
    rule_id TEXT NOT NULL, rule_name TEXT NOT NULL, kind TEXT NOT NULL,
    label TEXT NOT NULL, score REAL NOT NULL, track_id INTEGER NOT NULL,
    box TEXT NOT NULL, point TEXT NOT NULL, direction TEXT NOT NULL,
    acknowledged_at REAL, acknowledged_by TEXT,
    browser_sound INTEGER NOT NULL DEFAULT 1 CHECK(browser_sound IN (0,1))
);
CREATE INDEX IF NOT EXISTS rule_alarms_at ON rule_alarms(at);
CREATE INDEX IF NOT EXISTS rule_alarms_camera ON rule_alarms(camera, at);
"""


def _number(v, lo, hi):
    return type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi


def _integer(v, lo, hi):
    return type(v) is int and lo <= v <= hi


def _cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _on_segment(a, b, p, eps=1e-9):
    return abs(_cross(a, b, p)) <= eps and (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps and
        min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps)


def _intersects(a, b, c, d):
    p, q = _cross(a, b, c), _cross(a, b, d)
    u, v = _cross(c, d, a), _cross(c, d, b)
    if p * q < 0 and u * v < 0:
        return True
    return (_on_segment(a, b, c) or _on_segment(a, b, d) or
            _on_segment(c, d, a) or _on_segment(c, d, b))


def _distance(a, b, p):
    dx, dy = b[0] - a[0], b[1] - a[1]
    size = dx * dx + dy * dy
    frac = min(1., max(0., ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / max(size, 1e-12)))
    return math.hypot(p[0] - a[0] - frac * dx, p[1] - a[1] - frac * dy)


def _points(kind, raw):
    if (not isinstance(raw, list) or
            (len(raw) != 2 if kind == 'line' else not 3 <= len(raw) <= 12)):
        raise state.Error('Choose two points for a tripwire or 3–12 points for a polygon.')
    if any(not isinstance(p, (list, tuple)) or len(p) != 2 or
           any(not _number(v, 0, 1) for v in p) for p in raw):
        raise state.Error('Rule coordinates must be normalized x,y values from 0 to 1.')
    pts = [tuple(float(x) for x in p) for p in raw]
    if len(set(pts)) != len(pts):
        raise state.Error('Rule points must be distinct.')
    if kind == 'line':
        if math.dist(*pts) < .02:
            raise state.Error('Tripwire is too short.')
    else:
        n = len(pts)
        edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
        if any(math.dist(a, b) < .01 for a, b in edges):
            raise state.Error('Polygon edges must be at least 1% of the view.')
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in edges)) / 2
        if area < .0005:
            raise state.Error('Polygon is too small.')
        for i, (a, b) in enumerate(edges):
            for j in range(i + 1, n):
                if j == i + 1 or (i == 0 and j == n - 1):
                    continue
                if _intersects(a, b, *edges[j]):
                    raise state.Error('Polygon cannot cross itself.')
    return [list(p) for p in pts]


def validate(raw, cameras=None, *, generate=False):
    """Validate a bounded full rule set without activating recording or AI itself."""
    if not isinstance(raw, dict) or set(raw) - {'armed', 'rules'}:
        raise state.Error('Invalid alarm settings.')
    armed, rules = raw.get('armed', False), raw.get('rules', [])
    if type(armed) is not bool or not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise state.Error('Invalid arm state or too many alarm rules.')
    out, ids, counts = [], set(), {}
    for r in rules:
        if not isinstance(r, dict) or set(r) - _FIELDS:
            raise state.Error('Invalid alarm rule.')
        ident = r.get('id')
        if ident is None and generate:
            ident = secrets.token_hex(8)
        if not isinstance(ident, str) or not ID.fullmatch(ident) or ident in ids:
            raise state.Error('Every rule needs a unique valid ID.')
        ids.add(ident)
        name, camera = r.get('name'), r.get('camera')
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80 or not all(c.isprintable() for c in name):
            raise state.Error('Choose a rule name of up to 80 characters.')
        if not isinstance(camera, str) or not state.CHANNEL.fullmatch(camera) or (cameras is not None and camera not in cameras):
            raise state.Error('Choose a registered camera.')
        counts[camera] = counts.get(camera, 0) + 1
        if counts[camera] > MAX_PER_CAMERA:
            raise state.Error('At most 16 rules per camera.')
        kind = r.get('kind')
        if kind not in KINDS:
            raise state.Error('Choose a tripwire, polygon entry, exit or dwell rule.')
        enabled = r.get('enabled', True)
        browser_sound = r.get('browser_sound', True)
        if type(browser_sound) is not bool:
            raise state.Error('Browser alarm sound must be enabled or disabled.')
        classes = r.get('classes', ['person'])
        if (type(enabled) is not bool or not isinstance(classes, list) or not classes or
                any(not isinstance(c, str) or c not in CLASSES for c in classes) or len(set(classes)) != len(classes)):
            raise state.Error('Choose valid object classes for the alarm rule.')
        direction = r.get('direction', 'both')
        if direction not in DIRECTIONS or (kind != 'line' and direction != 'both'):
            raise state.Error('Direction is available only for tripwire rules.')
        confidence, min_area = r.get('confidence', 60), r.get('min_area', .002)
        cooldown, dwell = r.get('cooldown', 30), r.get('dwell', 5)
        if (not _integer(confidence, 20, 100) or not _number(min_area, 0, 1) or
                not _integer(cooldown, 0, 3600) or not _integer(dwell, 2, 1800)):
            raise state.Error('Check rule confidence, minimum size, cooldown and dwell time.')
        schedule = r.get('schedule', list(ALL_DAY))
        if (not isinstance(schedule, list) or len(schedule) != 7 or
                any(not isinstance(v, str) or len(v) != 24 or set(v) - {'0', '1'} for v in schedule)):
            raise state.Error('Alarm schedule must contain seven rows of 24 hour flags.')
        out.append(dict(id=ident, name=name.strip(), camera=camera, enabled=enabled,
                        kind=kind, classes=list(classes), points=_points(kind, r.get('points')),
                        direction=direction, confidence=confidence, min_area=float(min_area),
                        cooldown=cooldown, dwell=dwell, schedule=list(schedule), browser_sound=browser_sound))
    return dict(armed=armed, rules=out)


def settings():
    # A camera may be removed after saving settings; keep historical rule configuration readable.
    try:
        return validate(db.read(CONFIG, DEFAULT))
    except (ValueError, OSError) as e:
        raise state.Error('Alarm settings are invalid or unavailable.') from e


def configure(data):
    if not isinstance(data, dict) or not data or set(data) - {'armed', 'rules'}:
        raise state.Error('Invalid alarm settings.')
    old = DEFAULT if set(data)=={'armed','rules'} else settings()
    cfg = validate({**old, **data}, state.cameras() if 'rules' in data else None, generate=True)
    db.save(CONFIG, cfg)
    return cfg


def scheduled(rule, at):
    from . import regional
    local = regional.local_now(at)
    return rule['schedule'][local.weekday()][local.hour] == '1'


def _side(points, p):
    a, b = points
    distance = _cross(a, b, p) / math.dist(a, b)
    return 1 if distance > MARGIN else -1 if distance < -MARGIN else 0


def _inside(points, p):
    """True/False or None in a small dead-band surrounding a polygon edge."""
    edges = list(zip(points, points[1:] + points[:1]))
    if any(_distance(a, b, p) < MARGIN for a, b in edges):
        return None
    x, y = p
    inside = False
    for a, b in edges:
        if (a[1] > y) != (b[1] > y):
            if x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
                inside = not inside
    return inside


def _observation(r):
    if not isinstance(r, dict):
        return None
    ident, label, score, box = (r.get(k) for k in ('track_id', 'label', 'score', 'box'))
    if (type(ident) is not int or not 0 < ident <= 2**63 - 1 or label not in CLASSES or
            not _number(score, 0, 100) or not isinstance(box, (tuple, list)) or len(box) != 4 or
            not all(_number(p, 0, 1) for p in box)):
        return None
    y, x, Y, X = box
    if not y < Y or not x < X:
        return None
    return ident, label, float(score), tuple(box), ((x + X) / 2, Y), (X - x) * (Y - y)


@dataclass
class _Track:
    at: float
    side: int = 0
    side_point: tuple | None = None
    inside: bool | None = None
    pending: bool | None = None
    pending_count: int = 0
    pending_at: float = 0.
    entered: float | None = None
    seen_inside: int = 0
    dwell_fired: bool = False


class RuleEngine:
    """Pure normalized-coordinate state machine; exactly one call per tracker update."""

    def __init__(self, config=None):
        self.config = DEFAULT
        self.tracks = {}
        self.fired = {}
        self.camera_at = {}
        self.rules = {}
        self.set_config(config if config is not None else DEFAULT)

    def set_config(self, config):
        if config != self.config:
            self.tracks.clear()
            self.fired.clear()
            self.camera_at.clear()
        self.config = config
        self.rules = {}
        if config['armed']:
            for r in config['rules']:
                if r['enabled']:
                    self.rules.setdefault(r['camera'], []).append(r)

    def reset_camera(self, camera):
        # A disconnected stream cannot establish a continuous crossing/occupancy.
        for key in tuple(self.tracks):
            if key[0] == camera:
                del self.tracks[key]
        self.camera_at.pop(camera, None)

    def needs_refresh(self, camera, at):
        # Existing motion gating can pause up to 25s. Only a pending dwell
        # requires a small periodic recheck to verify continuous occupancy.
        for rule in self.rules.get(camera, ()):
            if rule['kind'] != 'dwell' or not scheduled(rule, at):
                continue
            for key, track in self.tracks.items():
                if key[:2] == (camera, rule['id']) and track.inside and not track.dwell_fired:
                    if 3 <= at-track.at <= MAX_GAP:
                        return True
        return False

    def _reset_rule(self, camera, rid):
        for table in (self.tracks, self.fired):
            for key in tuple(table):
                if key[:2] == (camera, rid):
                    del table[key]

    def _line(self, old, rule, point):
        side = _side(rule['points'], point)
        if not side:
            return None
        direction = None
        if old.side and old.side != side and old.side_point is not None:
            if _intersects(old.side_point, point, *rule['points']):
                direction = 'negative_to_positive' if side > 0 else 'positive_to_negative'
        old.side, old.side_point = side, point
        return direction if direction and rule['direction'] in ('both', direction) else None

    def _polygon(self, old, rule, point, at):
        inside = _inside(rule['points'], point)
        if inside is None:
            return None
        if old.inside is None:
            old.inside = inside
            if inside:
                old.entered, old.seen_inside = at, 1
            return None
        transition = None
        if inside != old.inside:
            if old.pending != inside:
                old.pending, old.pending_count, old.pending_at = inside, 1, at
            else:
                old.pending_count += 1
            if old.pending_count < 2:
                return None  # Two stable observations on the new side.
            old.inside, old.pending, old.pending_count = inside, None, 0
            transition = 'enter' if inside else 'exit'
            old.entered = old.pending_at if inside else None
            old.seen_inside = 2 if inside else 0
            old.dwell_fired = False
        else:
            old.pending, old.pending_count = None, 0
            if inside:
                old.seen_inside += 1
        if rule['kind'] == 'dwell':
            if (old.inside and inside and not old.dwell_fired and old.seen_inside >= 2 and
                    old.entered is not None and at - old.entered >= rule['dwell']):
                return 'dwell'
            return None
        return transition if transition == rule['kind'] else None

    def evaluate(self, camera, observations, at):
        if not _number(at, .001, 5e9) or not self.rules.get(camera):
            return []
        previous = self.camera_at.get(camera)
        if previous is not None and at <= previous:
            # Multiple observations must represent distinct frames; rewind resets tracking.
            if at == previous:
                return []
            for rule in self.rules[camera]:
                self._reset_rule(camera, rule['id'])
        self.camera_at[camera] = at
        for key, tr in tuple(self.tracks.items()):
            if key[0] == camera and at - tr.at > MAX_GAP:
                del self.tracks[key]
        for key, expiry in tuple(self.fired.items()):
            if expiry <= at:
                del self.fired[key]
        objects = []
        seen = set()
        for raw in observations[:MAX_TRACKS]:
            ob = _observation(raw)
            if ob and ob[0] not in seen:
                objects.append(ob)
                seen.add(ob[0])
        alarms = []
        for rule in self.rules[camera]:
            rid = rule['id']
            if not scheduled(rule, at):
                self._reset_rule(camera, rid)
                continue
            for track, label, score, box, point, area in objects:
                key = (camera, rid, track)
                if label not in rule['classes'] or score < rule['confidence'] or area < rule['min_area']:
                    # Do not bridge crossings through frames below the configured rule threshold.
                    self.tracks.pop(key, None)
                    continue
                old = self.tracks.get(key)
                if old is None or at - old.at > MAX_GAP:
                    old = _Track(at)
                    self.tracks[key] = old
                old.at = at
                direction = (self._line(old, rule, point) if rule['kind'] == 'line'
                             else self._polygon(old, rule, point, at))
                if not direction or at < self.fired.get(key, -1e20):
                    continue
                if rule['cooldown']:
                    # A storm of new tracks cannot grow cooldown memory without bound.
                    if key not in self.fired and len(self.fired) >= MAX_COOLDOWNS:
                        continue
                    self.fired[key] = at + rule['cooldown']
                if direction == 'dwell':
                    old.dwell_fired = True
                alarms.append(dict(id=secrets.token_hex(16), at=at, camera=camera,
                                   rule_id=rid, rule_name=rule['name'], kind=rule['kind'],
                                   label=label, score=score, track_id=track,
                                   box=list(box), point=list(point), direction=direction, browser_sound=rule.get('browser_sound', True)))
        return alarms


@contextlib.contextmanager
def _connection():
    # Use the same local, marker-verified SQLite disk and lock as diagnostics.
    with diagnostics.connection() as con:
        con.executescript(_SCHEMA)
        # Existing alarm history remains intact. Old rules/rows retain the prior
        # browser sound behavior; migration is idempotent across worker/web polls.
        if 'browser_sound' not in {r[1] for r in con.execute('PRAGMA table_info(rule_alarms)')}:
            try:
                con.execute('ALTER TABLE rule_alarms ADD COLUMN browser_sound INTEGER NOT NULL DEFAULT 1 CHECK(browser_sound IN (0,1))')
            except sqlite3.OperationalError:
                if 'browser_sound' not in {r[1] for r in con.execute('PRAGMA table_info(rule_alarms)')}:
                    raise
        yield con


def _prune(con, now):
    days = diagnostics.settings()['days']
    con.execute('DELETE FROM rule_alarms WHERE at<?', (now - days * 86400,))
    _bound(con)
    diagnostics.prune(con, diagnostics.settings())


def _bound(con):
    # Indexed rowid range keeps the journal bounded even during an alarm storm.
    con.execute('DELETE FROM rule_alarms WHERE rowid <= (SELECT max(rowid)-50000 FROM rule_alarms)')


def _maybe_prune(con, now):
    last=con.execute("SELECT at FROM housekeeping WHERE key='alarm_prune'").fetchone()
    if not last or now-last[0]>=300:
        _prune(con, now)
        con.execute("INSERT OR REPLACE INTO housekeeping VALUES('alarm_prune',?)",(now,))


def _row(values):
    row = dict(zip(('id', 'at', 'camera', 'rule_id', 'rule_name', 'kind', 'label', 'score',
                    'track_id', 'box', 'point', 'direction', 'acknowledged_at', 'acknowledged_by', 'browser_sound'), values))
    row['box'] = json.loads(row['box'])
    row['point'] = json.loads(row['point'])
    row['acknowledged'] = row['acknowledged_at'] is not None
    row['browser_sound'] = bool(row['browser_sound'])
    return row


def persist(rows):
    if not rows:
        return
    now = time.time()
    with _connection() as con:
        con.execute('BEGIN IMMEDIATE')
        for a in rows:
            cursor = con.execute("""INSERT OR IGNORE INTO rule_alarms
                (id,at,camera,rule_id,rule_name,kind,label,score,track_id,box,point,direction,browser_sound)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (a['id'], a['at'], a['camera'], a['rule_id'], a['rule_name'], a['kind'],
                 a['label'], a['score'], a['track_id'], json.dumps(a['box']), json.dumps(a['point']), a['direction'], int(a.get('browser_sound', True) is not False)))
            if cursor.rowcount:
                # One local alarm journal + matching diagnostics entry. No outbound action.
                detail = ' '.join((a['rule_name'] + ' · ' + a['kind'] + ' · ' + a['label']).split())[:240]
                con.execute('INSERT INTO events(at,level,source,event,detail) VALUES(?,?,?,?,?)',
                            (a['at'], 'warning', a['camera'], 'alarm_rule', detail))
        _bound(con)
        _maybe_prune(con, now)


def recent(camera='', ack='all', limit=250):
    if (not isinstance(camera, str) or (camera and not state.CHANNEL.fullmatch(camera)) or
            ack not in ('all', 'open', 'acked') or not _integer(limit, 1, 1000)):
        raise state.Error('Invalid alarm filter.')
    clauses, args = [], []
    if camera:
        clauses.append('camera=?')
        args.append(camera)
    if ack == 'open':
        clauses.append('acknowledged_at IS NULL')
    elif ack == 'acked':
        clauses.append('acknowledged_at IS NOT NULL')
    with _connection() as con:
        _maybe_prune(con, time.time())
        rows = con.execute('SELECT * FROM rule_alarms' +
                           (' WHERE ' + ' AND '.join(clauses) if clauses else '') +
                           ' ORDER BY at DESC,id DESC LIMIT ?', (*args, limit)).fetchall()
    return [_row(r) for r in rows]


def acknowledge(ident, actor):
    if (not isinstance(ident, str) or not ALARM_ID.fullmatch(ident) or
            not isinstance(actor, str) or not actor or len(actor) > 120 or not all(ch.isprintable() for ch in actor)):
        raise state.Error('Choose a valid alarm.')
    with _connection() as con:
        con.execute('BEGIN IMMEDIATE')
        con.execute('UPDATE rule_alarms SET acknowledged_at=?,acknowledged_by=? WHERE id=? AND acknowledged_at IS NULL',
                    (time.time(), actor, ident))
        row = con.execute('SELECT * FROM rule_alarms WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise state.Error('Alarm not found.')
    return _row(row)


class Runtime:
    """Refresh config at most once per second; errors never stop camera processing."""

    def __init__(self):
        self.engine = RuleEngine()
        self.next_refresh = 0.
        self.error = ''

    def _refresh(self):
        now = time.monotonic()
        if now >= self.next_refresh:
            self.next_refresh = now + 1.
            try:
                self.engine.set_config(settings())
                if self.error == 'Alarm configuration unavailable':self.error = ''
            except (OSError, ValueError):
                self.engine.set_config(DEFAULT)
                self.error = 'Alarm configuration unavailable'

    def needs_refresh(self, camera, at):
        self._refresh()
        return self.engine.needs_refresh(camera, at)

    def reset_camera(self, camera):
        self.engine.reset_camera(camera)

    def observe(self, camera, objects, at):
        self._refresh()
        try:
            rows = self.engine.evaluate(camera, objects, at)
            persist(rows)
            if rows:
                self.error = ''
            return rows
        except (OSError, ValueError, sqlite3.Error):
            self.error = 'Alarm storage unavailable'
            return []

