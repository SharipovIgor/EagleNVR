"""Linux identities and a narrow, root-owned host administration socket."""
import json
import os
from pathlib import Path
import pwd
import re
import socket
import struct
PATH=Path('/etc/eagle-nvr/pam-users.json')
SOCKET='/run/eagle-host-api/control'
NAME=re.compile(r'[a-z_][a-z0-9_-]{0,31}')
ROLES=('admin','operator','viewer')

def records():
    try:
        for part in (PATH.parent,PATH):
            st=part.lstat()
            if part.is_symlink() or st.st_uid or st.st_mode & 0o022:return {}
        data=json.loads(PATH.read_text())
        out={}
        for name,value in data.items():
            if not NAME.fullmatch(name):continue
            if isinstance(value,str):value=dict(role=value,enabled=True,managed=False,revision='')
            if not isinstance(value,dict) or value.get('role') not in ROLES:continue
            if name=='root' and value['role']!='admin':continue
            out[name]=dict(role=value['role'],enabled=value.get('enabled') is True,managed=value.get('managed') is True,revision=str(value.get('revision','')))
        return out
    except (OSError,ValueError,AttributeError,TypeError):return {}

def roles():
    return {k:v['role'] for k,v in records().items() if v['enabled']}

def pam(name,password):
    if not isinstance(password,str) or not password or '\x00' in password:return False
    try:
        account=pwd.getpwnam(name)
        if account.pw_uid==0 and name!='root':return False
        fields=[name.encode(),password.encode(),b'eagle-nvr',b'']
        if any(len(f)>4096 for f in fields):return False
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
            sock.settimeout(6)
            sock.connect('/run/eagle-saslauthd/mux')
            if struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=0:return False
            sock.sendall(b''.join(struct.pack('!H',len(f))+f for f in fields))
            with sock.makefile('rb') as stream:
                size=struct.unpack('!H',stream.read(2))[0]
                return 2<=size<=1024 and stream.read(size).split(b' ',1)[0]==b'OK'
    except (KeyError,OSError,struct.error):return False

def verify(name,password):
    return name in roles() and pam(name,password)

def available():
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
            sock.settimeout(1);sock.connect(SOCKET)
            return struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]==0
    except OSError:return False

def call(actor,password,action,data):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
            sock.settimeout(90);sock.connect(SOCKET)
            if struct.unpack('3i',sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=0:raise ValueError('Untrusted host helper.')
            msg=json.dumps(dict(actor=actor,admin=password,action=action,data=data)).encode()
            if len(msg)>32768:raise ValueError('Request too large.')
            sock.sendall(msg+b'\n')
            with sock.makefile('rb') as f:out=json.loads(f.readline(65536))
            if 'error' in out:raise ValueError(out['error'])
            return out
    except (OSError,ValueError) as e:
        if isinstance(e,ValueError) and not isinstance(e,json.JSONDecodeError):raise
        raise ValueError('Host administration unavailable. Check eagle-host-api.service.') from None
