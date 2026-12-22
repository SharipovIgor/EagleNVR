"""Password-protected settings archives. No executable files, no extraction by path."""
import base64
import contextlib
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import tempfile
import time
import threading

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
import credentials as db
from .state import CHANNEL, VOLUME, RUNTIME_VARS, Error, atomic, directory, validate, DEFAULT

FILES=('panel-auth.json','users.json','panel-settings.json','cameras.json','camera-auth.json',
       'camera-vault.key','stream-secret.key','stream-sources.json','stream-source-info.json','mediamtx.yml','tls/server.crt',
       'tls/server.key','webssh-targets.json','webssh-vault.key','eagle.json','volumes.json','eagle-data-store.json',
       'eagle-env.json','eagle-schedule.json','eagle-alarms.json','regional.json')
MAGIC=b'EAGLE-NVR-1\0'
LIMIT=8*1024*1024
GATE=threading.BoundedSemaphore(1)
ENC=lambda b:base64.b64encode(b).decode('ascii')


def derive(passphrase,salt):
    if not isinstance(passphrase,str) or not 12<=len(passphrase)<=512:
        raise Error('Use a recovery passphrase of 12–512 characters.')
    return base64.urlsafe_b64encode(Scrypt(salt=salt,length=32,n=2**16,r=8,p=1).derive(passphrase.encode()))


def catalog():
    files={}
    for name in FILES:
        path=db.ROOT/name
        if path.is_symlink() or path.parent.is_symlink():raise Error('Symlinks are not supported in configuration files.')
        if path.is_file():
            if path.stat().st_size>LIMIT:raise Error('A configuration file exceeds the size limit.')
            files[name]=path.read_bytes()
    files.setdefault('cameras.json',b'{"cameras":{}}')
    env={key:os.environ[key] for key in RUNTIME_VARS if key in os.environ}
    if env:files['eagle-env.json']=json.dumps({**json.loads(files.get('eagle-env.json',b'{}')),**env}).encode()
    return files


def inspect_files(files):
    if set(files)-set(FILES) or not {'panel-auth.json','cameras.json'}<=set(files):
        raise Error('Unrecognized or incomplete configuration.')
    d={k:json.loads(v) for k,v in files.items() if k.endswith('.json')}
    if any(not isinstance(v,dict) for v in d.values()):raise Error('Invalid settings.')
    cameras=d['cameras.json']['cameras']
    for name,ip in cameras.items():
        if not CHANNEL.fullmatch(name):raise Error('Invalid channel.')
        ipaddress.ip_address(ip)
    legacy=d['panel-auth.json']
    for k in ('username','salt','hash'):
        if not isinstance(legacy[k],str):raise Error('Invalid bootstrap account.')
    users=d.get('users.json',{legacy['username']:{**legacy,'role':'admin','enabled':True}})
    for name,u in users.items():
        if (not re.fullmatch(r'[A-Za-z0-9_.@-]{1,64}',name) or type(u['enabled'])!=bool or
                u['role'] not in ('viewer','operator','admin') or len(bytes.fromhex(u['salt']))!=16
                or len(bytes.fromhex(u['hash']))!=64):
            raise Error('Invalid user account.')
        if u.get('webssh_key'):
            Fernet(files['webssh-vault.key']).decrypt(u['webssh_key']['encrypted'].encode())
    if not any(u['role']=='admin' and u['enabled'] for u in users.values()):raise Error('No active administrator.')
    for row in d.get('camera-auth.json',{}).values():
        if 'encrypted' in row:Fernet(files['camera-vault.key']).decrypt(row['encrypted'].encode())
    for row in d.get('stream-sources.json',{}).values():
        for value in row.values():Fernet(files['stream-secret.key']).decrypt(value.encode())
    if ('tls/server.key' in files)!=('tls/server.crt' in files):raise Error('Incomplete TLS credentials.')
    if 'tls/server.key' in files:
        with tempfile.TemporaryDirectory() as td:
            for part in ('key','crt'):atomic(Path(td)/part,files['tls/server.'+part])
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(td+'/crt',td+'/key')
    if 'mediamtx.yml' in files:
        import yaml
        if not isinstance(yaml.safe_load(files['mediamtx.yml']),dict):raise Error('Invalid media configuration.')
    for name,v in d.get('volumes.json',{}).items():
        if not VOLUME.fullmatch(name) or not re.fullmatch('[0-9a-f]{32}',v['id']) or not Path(v['path']).is_absolute():
            raise Error('Invalid storage profile.')
    store=d.get('eagle-data-store.json',{})
    if store and (not isinstance(store,dict) or store.get('volume') not in d.get('volumes.json',{}) or not re.fullmatch('[a-f0-9]{32}',str(store.get('id','')))):
        raise Error('Invalid dedicated SQLite storage settings.')
    validate({**DEFAULT,**d.get('eagle.json',{})},cameras)
    if 'regional.json' in d:
        from .regional import validate as validate_regional
        validate_regional(d['regional.json'])
    if 'eagle-alarms.json' in d:
        from .alarm_rules import validate as validate_alarms
        validate_alarms(d['eagle-alarms.json'])
    return dict(cameras=len(cameras),users=len(users),volumes=len(d.get('volumes.json',{})),files=len(files))


def pack(passphrase=None,*,secret=None,files=None):
    files=files if files is not None else catalog()
    inspect_files(files)
    if secret is None:
        salt=os.urandom(16)
        key=derive(passphrase,salt)
    else:salt,key=bytes.fromhex(secret['salt']),secret['key'].encode('ascii')
    data=json.dumps(dict(version=1,created=int(time.time()),files={k:ENC(v) for k,v in files.items()})).encode()
    result=MAGIC+salt+Fernet(key).encrypt(data)
    if len(result)>LIMIT:raise Error('Settings exceed the backup size limit.')
    return result


def unpack(blob,passphrase):
    if len(blob)>LIMIT or not blob.startswith(MAGIC):raise Error('Choose a valid .eagle backup.')
    offset=len(MAGIC)+16
    try:
        obj=json.loads(Fernet(derive(passphrase,blob[len(MAGIC):offset])).decrypt(blob[offset:]))
        if obj['version']!=1:raise Error('Unsupported backup version.')
        files={k:base64.b64decode(v,validate=True) for k,v in obj['files'].items()}
        summary=inspect_files(files)
        return files,dict(summary,created=obj['created'],digest=hashlib.sha256(blob).hexdigest())
    except Error:raise
    except Exception:raise Error('Wrong recovery passphrase, corrupted backup or missing key.') from None


def restore(files,*,online=False):
    summary=inspect_files(files)
    root=db.ROOT
    current_store=root/'eagle-data-store.json'
    if current_store.exists() and current_store.read_bytes()!=files.get('eagle-data-store.json'):
        raise Error('Restore the dedicated SQLite data store separately before changing its location.')
    if online and not current_store.exists() and 'eagle-data-store.json' in files:
        raise Error('Stop Eagle and restore the dedicated SQLite data store locally.')
    if root.is_symlink() or (root/'tls').is_symlink():raise Error('Invalid destination.')
    root.mkdir(parents=True,exist_ok=True)
    (root/'tls').mkdir(mode=0o700,exist_ok=True)
    before={}
    for name in (*FILES,'.setup-code','.web-password','network-pending.json'):
        p=root/name
        if p.is_symlink():raise Error('Invalid configuration destination.')
        if p.exists():before[name]=p.read_bytes()
    changed=[]
    try:
        for name in (*FILES,'.setup-code','.web-password','network-pending.json'):
            if before.get(name)==files.get(name):continue
            p=root/name
            changed.append(name)
            if name in files:atomic(p,files[name])
            else:p.unlink(missing_ok=True)
        atomic(root/'eagle-reload',secrets.token_bytes(16))
    except Exception:
        for name in reversed(changed):
            if name in before:atomic(root/name,before[name])
            else:(root/name).unlink(missing_ok=True)
        raise
    return summary


def configure(name,hours,phrase):
    if hours not in (1,6,12,24):raise Error('Choose a supported interval.')
    directory(name,'backups',create=True)
    salt=os.urandom(16)
    settings=dict(volume=name,hours=hours,salt=salt.hex(),key=derive(phrase,salt).decode())
    db.save('eagle-schedule.json',settings)
    return automatic(force=True)


def automatic(force=False):
    cfg=db.read('eagle-schedule.json',{})
    if not cfg:return {}
    now=time.time()
    status=db.read('eagle-last-backup.json',{})
    if not force and now-status.get('attempt',0)<(cfg['hours']*3600 if status.get('ok') else 300):
        return status
    try:
        folder=directory(cfg['volume'],'backups',create=True)
        name=time.strftime('eagle-%Y%m%d-%H%M%S-',time.gmtime(now))+secrets.token_hex(4)+'.eagle'
        blob=pack(secret=cfg)
        atomic(folder/name,blob)
        if (folder/name).read_bytes()!=blob:raise OSError('Incomplete backup')
        status=dict(attempt=int(now),ok=True,file=name)
    except Exception:
        status=dict(attempt=int(now),ok=False)
    db.save('eagle-last-backup.json',status)
    return status


def schedule():
    cfg=db.read('eagle-schedule.json',{})
    return dict(volume=cfg.get('volume',''),hours=cfg.get('hours',0),last=db.read('eagle-last-backup.json',{}))
