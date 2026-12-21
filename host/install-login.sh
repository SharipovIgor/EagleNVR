#!/bin/bash
# Enable Linux login for explicitly selected existing users, without a shared account.
set -euo pipefail
[[ $EUID == 0 && $# -ge 2 ]] || {
    echo 'Usage: sudo host/install-login.sh WEB_SERVICE_USER LINUX_ADMIN [LINUX_ADMIN ...]' >&2; exit 1;
}
web=$1; shift
gid=$(id -g "$web"); uid=$(id -u "$web")
[[ $gid =~ ^[0-9]+$ && $uid -gt 0 ]] || exit 1
[[ -x /usr/sbin/saslauthd ]] || { echo 'Install sasl2-bin first.' >&2; exit 1; }
install -d -o root -g root -m 0755 /etc/eagle-nvr
/usr/bin/python3 -I - "$gid" "$@" <<'PY'
import json,os,pwd,re,sys,tempfile
from pathlib import Path
gid=int(sys.argv[1])
path=Path('/etc/eagle-nvr/pam-users.json')
db={}
if path.exists():
    st=path.lstat()
    if path.is_symlink() or st.st_uid!=0 or st.st_mode&0o022:sys.exit('Unsafe Eagle Linux role file')
    db=json.loads(path.read_text())
    if not isinstance(db,dict):sys.exit('Invalid Eagle Linux role file')
for user in sys.argv[2:]:
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',user):sys.exit('Invalid Linux user name')
    try: acct=pwd.getpwnam(user)
    except KeyError:sys.exit('Linux account does not exist: '+user)
    if not 1000<=acct.pw_uid<60000 or acct.pw_shell.endswith(('/false','/nologin')):
        sys.exit('Choose a regular Linux account with a login shell: '+user)
    if user not in db:db[user]=dict(role='admin',enabled=True,managed=False)
    elif db[user]!='admin' and not(isinstance(db[user],dict) and db[user].get('role')=='admin' and db[user].get('enabled') is True):
        sys.exit('Existing role differs; use the existing host administrator to change it.')
fd,temp=tempfile.mkstemp(dir=path.parent,prefix='.pam-users.')
try:
    with os.fdopen(fd,'w') as f:
        os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),0o640);json.dump(db,f);f.flush();os.fsync(f.fileno())
    os.replace(temp,path)
finally:
    if os.path.exists(temp):os.unlink(temp)
PY
if [[ ! -e /etc/pam.d/eagle-nvr ]]; then
    install -o root -g root -m 0644 /dev/stdin /etc/pam.d/eagle-nvr <<'EOF'
auth requisite pam_succeed_if.so uid >= 1000 uid < 60000
@include common-auth
@include common-account
EOF
fi
if [[ ! -e /etc/systemd/system/eagle-login.service ]]; then
    install -o root -g root -m 0644 /dev/stdin /etc/systemd/system/eagle-login.service <<EOF
[Unit]
Description=Eagle NVR local PAM login
[Service]
Type=forking
Group=$gid
RuntimeDirectory=eagle-saslauthd
RuntimeDirectoryMode=0750
ExecStart=/usr/sbin/saslauthd -a pam -m /run/eagle-saslauthd -n 2
ExecStartPost=/usr/bin/chmod 0750 /run/eagle-saslauthd
ExecStartPost=/usr/bin/chgrp $gid /run/eagle-saslauthd/mux
ExecStartPost=/usr/bin/chmod 0660 /run/eagle-saslauthd/mux
Restart=on-failure
PrivateTmp=yes
ProtectHome=yes
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
fi
systemctl enable --now eagle-login.service
systemctl is-active --quiet eagle-login.service
test -S /run/eagle-saslauthd/mux
