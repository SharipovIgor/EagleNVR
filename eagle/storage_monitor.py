"""Daily recorder storage health: one background worker, bounded persisted snapshots."""
import contextlib
import fcntl
import json
import math
import os
import secrets
import stat
import threading
import time
from pathlib import Path

import credentials as db
from . import data_store, diagnostics, state, storage_health

MAX_VOLUMES = 64
MAX_REPORT = 512 * 1024
DAILY = 23 * 3600 + 55 * 60
POLL = 5
MANUAL_COOLDOWN = 30


def _registered():
    raw = db.read('volumes.json', {})
    if not isinstance(raw, dict):
        return {}
    return {n: v for n, v in sorted(raw.items())[:MAX_VOLUMES]
            if state.VOLUME.fullmatch(n) and isinstance(v, dict) and isinstance(v.get('id'), str)}


def _read(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > MAX_REPORT:
                raise state.Error('Invalid storage health report.')
            value = json.loads(handle.read(MAX_REPORT + 1))
            return value if isinstance(value, dict) else {}
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeError):
        return {}


def _save(path, value):
    data = json.dumps(value, separators=(',', ':'), allow_nan=False).encode()
    if len(data) > MAX_REPORT:
        raise state.Error('Storage health report exceeds limit.')
    state.atomic(path, data)


@contextlib.contextmanager
def _store():
    # A configured but missing data disk never falls back to the system disk.
    with data_store.lock():
        folder = data_store.directory()
        if data_store.filesystem_type(str(folder), folder.stat().st_dev) not in data_store.LOCAL_FS:
            raise state.Error('Storage monitor needs a verified local data filesystem.')
        fd = os.open(folder / '.storage-health.lock',
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise state.Error('Invalid storage health lock.')
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield folder
        finally:
            os.close(fd)


def _row(report, name, identity):
    row = report.get(name, {})
    return row if isinstance(row, dict) and row.get('_identity') == identity else {}


def _token(requests, name, identity):
    item = requests.get(name, {})
    return item if isinstance(item, dict) and item.get('identity') == identity else {}


def _public(row, pending=False):
    if not row:
        return {'status': 'not_checked', 'ready': False, 'checked_at': None,
                'smart': {'status': 'not_checked'}, 'pending': pending}
    return {**{k: v for k, v in row.items() if not k.startswith('_')}, 'pending': pending}


def _name(name):
    if not isinstance(name, str) or name not in (registered := _registered()):
        raise state.Error('Choose a registered storage disk.')
    return registered[name]['id']


def snapshot(name):
    identity = _name(name)
    try:
        with _store() as folder:
            row = _row(_read(folder / 'storage-health.json'), name, identity)
            req = _token(_read(folder / 'storage-health-requests.json'), name, identity)
            return _public(row, bool(req and req.get('token') != row.get('_request_token')))
    except (OSError, state.Error):
        return {'status': 'unavailable', 'ready': False, 'checked_at': None,
                'smart': {'status': 'not_checked'}, 'pending': False,
                'reason': 'Storage health state unavailable.'}


def request(name):
    """Queue a manual check; never issue SMART or disk IO on the web request thread."""
    identity = _name(name)
    now = time.time()
    with _store() as folder:
        path = folder / 'storage-health-requests.json'
        registry = _registered()
        requests = {n: v for n, v in _read(path).items()
                    if n in registry and isinstance(v, dict) and v.get('identity') == registry[n]['id']}
        row = _row(_read(folder / 'storage-health.json'), name, identity)
        old = _token(requests, name, identity)
        if old:
            pending = old.get('token') != row.get('_request_token')
            requested = old.get('at', 0)
            if pending or isinstance(requested, (float, int)) and 0 <= now-requested < MANUAL_COOLDOWN:
                return _public(row, pending)
        requests[name] = {'identity': identity, 'at': now, 'token': secrets.token_hex(8)}
        _save(path, requests)
        return _public(row, True)


def _check(name):
    try:
        folder = state.volume(name)  # verifies registered mount's identity marker
        result = storage_health.inspect_storage(folder, minimum_free_bytes=256*1024*1024,
                                                probe_smart=True)
        # Recheck registration after inspection, even if underlying mount changes.
        if state.volume(name) != folder:
            raise state.Error('Storage identity changed during check.')
        return result
    except (OSError, state.Error, ValueError):
        return {'status': 'unavailable', 'ready': False, 'checked_at': int(time.time()),
                'smart': {'status': 'not_checked'}, 'passport': {'status':'unavailable'}, 'reason': 'Storage offline or identity changed.'}


def _transition(previous, current):
    # Preserve last confirmed state through skipped, sleeping or unavailable probes.
    status = current.get('smart', {}).get('status')
    confirmed = previous.get('_confirmed')
    if status == 'warning':
        return 'warning', None if confirmed == 'warning' else 'storage_smart_warning'
    if status == 'healthy':
        return 'healthy', 'storage_smart_restored' if confirmed == 'warning' else None
    return confirmed, None


class StorageMonitor:
    """One daemon thread, no recorder-loop disk probing or blocking joins."""
    def __init__(self):
        self.done = threading.Event()
        self.thread = None

    def tick(self):
        if self.thread is None and not self.done.is_set():
            self.thread = threading.Thread(target=self._loop, name='storage-health', daemon=True)
            self.thread.start()

    def close(self):
        self.done.set()

    def _loop(self):
        while not self.done.is_set():
            delay = POLL
            try:
                self.run_once()
            except Exception:
                delay = 60
            self.done.wait(delay)

    def run_once(self):
        volumes = _registered()
        if not volumes:
            return
        with _store() as folder:
            report = _read(folder / 'storage-health.json')
            requests = _read(folder / 'storage-health-requests.json')
        # One pass, bounded by MAX_VOLUMES; one drive at a time.
        for name, info in volumes.items():
            if self.done.is_set():
                return
            identity = info['id']
            row = _row(report, name, identity)
            req = _token(requests, name, identity)
            now, last = time.time(), row.get('checked_at')
            pending = bool(req and req.get('token') != row.get('_request_token'))
            due = 'passport' not in row or not isinstance(last, (int, float)) or not math.isfinite(last) or now-last < 0 or now-last >= DAILY
            if not pending and not due:
                continue
            checked = _check(name)
            if _registered().get(name, {}).get('id') != identity:
                continue
            confirmed, event = _transition(row, checked)
            checked.update(_identity=identity, _request_token=req.get('token'),
                           _confirmed=confirmed)
            # Atomic replacement limits writes to actual checks. Keep only currently registered identities.
            with _store() as folder:
                current = _registered()
                if current.get(name, {}).get('id') != identity:
                    continue
                path = folder / 'storage-health.json'
                latest = {n: v for n, v in _read(path).items() if n in current
                          and isinstance(v, dict) and v.get('_identity') == current[n]['id']}
                latest[name] = checked
                _save(path, latest)
            if event:
                level = 'warning' if event == 'storage_smart_warning' else 'info'
                diagnostics.log('storage', event, name + ': SMART ' + confirmed, level)
