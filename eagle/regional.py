"""Recorder civil-time and recognition-region policy; epoch timestamps remain UTC."""
import datetime as dt
import os
import time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones
import credentials as db

CONFIG = 'regional.json'
REGIONS = ('universal', 'north_america', 'europe', 'china')
LOCALES = ('en-US', 'en-GB', 'es-US', 'es-ES', 'fr-FR', 'de-DE', 'it-IT', 'pt-PT', 'ru-RU', 'uk-UA', 'zh-CN')
DATE_FORMATS = ('locale', 'ymd', 'mdy', 'dmy')
TIME_FORMATS = ('24h', '12h')
_cache = None

@lru_cache(maxsize=2)
def zones():
    return tuple(sorted(available_timezones()))

def host_timezone():
    candidates = [os.environ.get('TZ','').lstrip(':')]
    try: candidates.append(Path('/etc/timezone').read_text().strip())
    except OSError: pass
    try: candidates.append(str(Path('/etc/localtime').resolve()).split('/zoneinfo/', 1)[1])
    except (OSError, IndexError): pass
    for value in candidates:
        if value in zones(): return value
    return 'UTC'

def defaults():
    return dict(region='universal', timezone=host_timezone(), locale='en-US',
                date_format='locale', time_format='24h')

def validate(data):
    """Validate complete persisted config; partial updates merge in configure()."""
    if not isinstance(data,dict) or set(data) != {'region','timezone','locale','date_format','time_format'}:
        raise ValueError('Invalid regional settings.')
    allowed = dict(region=REGIONS, timezone=zones(), locale=LOCALES,
                   date_format=DATE_FORMATS, time_format=TIME_FORMATS)
    for key, choices in allowed.items():
        if not isinstance(data[key],str) or data[key] not in choices:
            raise ValueError('Invalid '+key.replace('_',' ')+'.')
    return dict(data)

def settings():
    """Short cache bounds hot-path reads; separate workers reload within two seconds."""
    global _cache
    now=time.monotonic()
    key=(str(db.ROOT), os.environ.get('TZ'))
    if _cache is not None and _cache[0]==key and now-_cache[1]<2:
        return dict(_cache[2])
    try:
        data=db.read(CONFIG,{})
        cfg=validate(data) if data else defaults()
    except (ValueError, OSError, TypeError):
        cfg=defaults()
    _cache=(key,now,cfg)
    return dict(cfg)

def configure(data):
    global _cache
    if not isinstance(data,dict) or not data or set(data)-set(defaults()):
        raise ValueError('Invalid regional settings.')
    cfg=validate({**settings(),**data})
    # credentials.save uses atomic replace and a 0600 temporary file.
    db.save(CONFIG,cfg)
    _cache=None
    return cfg

def local_now(epoch=None):
    """Selected recorder civil timezone, including DST; never alters host clock."""
    return dt.datetime.fromtimestamp(time.time() if epoch is None else epoch, ZoneInfo(settings()['timezone']))

def public(admin=False):
    now=time.time()
    cfg=settings()
    result=dict(**cfg, epoch=now, clock_mode='host', host_clock_managed=True)
    if admin: result['timezones']=zones()
    return result
