import os,json,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def read(name,default):
    try:return json.loads((ROOT/name).read_text())
    except FileNotFoundError:return default
def save(name,data):
    fd,tmp=tempfile.mkstemp(dir=ROOT)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(data,f,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,ROOT/name)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def vault():
    from cryptography.fernet import Fernet
    path=ROOT/'camera-vault.key'
    try:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb') as f:f.write(Fernet.generate_key())
    except FileExistsError:pass
    if path.stat().st_mode & 0o077:raise RuntimeError('Unsafe vault key permissions')
    return Fernet(path.read_bytes())
def seal(user,password):
    return {'encrypted':vault().encrypt(json.dumps([user,password]).encode()).decode()}
def camera_auth(ip):
    d=read('camera-auth.json',{}).get(ip)
    if not d:return os.getenv('CAMERA_AUTH','admin:')
    if 'encrypted' in d:
        u,p=json.loads(vault().decrypt(d['encrypted'].encode()))
        return u+':'+p
    return d['username']+':'+d['password']
def migrate_vault():
    db=read('camera-auth.json',{})
    old={ip:camera_auth(ip) for ip in db}
    for ip,d in db.items():
        if 'encrypted' not in d:db[ip]=seal(d['username'],d['password'])
    save('camera-auth.json',db)
    assert all(camera_auth(ip)==v for ip,v in old.items())
    return len(db)
