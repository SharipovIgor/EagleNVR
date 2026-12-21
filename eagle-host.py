"""Local, explicit host operations. No web process runs this module."""
import argparse
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys

def create_accounts(users,apply):
    for name,user in users.items():
        if not user.get('enabled'):continue
        if name=='root' or not re.fullmatch('[a-z_][a-z0-9_-]{0,24}',name):
            print('Skipped unsupported Linux account name',repr(name))
            continue
        target=name
        try:pwd.getpwnam(target)
        except KeyError:pass
        else:
            print(target,'already present, unchanged')
            continue
        print('Create locked service identity',target)
        if apply:subprocess.run(['/usr/sbin/useradd','--system','--no-create-home','--shell','/usr/sbin/nologin',target],check=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['users','dhcp'])
    p.add_argument('--apply',action='store_true')
    p.add_argument('--device')
    p.add_argument('--first')
    p.add_argument('--last')
    p.add_argument('--isolated',action='store_true',help='Confirmed no other DHCP server is present')
    p.add_argument('--data',type=Path,default=Path(__file__).resolve().parent)
    a=p.parse_args()
    if a.apply and os.geteuid()!=0:p.error('Apply from a trusted host administrator session.')
    if a.action=='users':
        f=a.data/'users.json'
        users=json.loads(f.read_text()) if f.exists() else {json.loads((a.data/'panel-auth.json').read_text())['username']:{'enabled':True}}
        return create_accounts(users,a.apply)
    from system_network import dhcp_plan
    plan=dhcp_plan(vars(a),json.loads((a.data/'cameras.json').read_text())['cameras'].values())
    print(plan)
    if not a.apply:return
    if not a.isolated:p.error('Confirm network isolation first.')
    if ':67 ' in subprocess.check_output(['/usr/bin/ss','-Huln'],text=True):p.error('DHCP port already occupied.')
    dest=Path('/etc/eagle-camera-dhcp.conf')
    with dest.open('x') as out:out.write(plan)
    try:
        cmd=['/usr/sbin/dnsmasq','--conf-file='+str(dest)]
        subprocess.run(cmd+['--test'],check=True)
        subprocess.run(['/usr/bin/systemd-run','--unit=eagle-camera-dhcp','--collect',*cmd,'--keep-in-foreground'],check=True)
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    print('Temporary service. Stop with systemctl stop eagle-camera-dhcp.')
if __name__=='__main__':main()
