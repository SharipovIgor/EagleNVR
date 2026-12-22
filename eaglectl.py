#!/usr/bin/env python3
import argparse
import getpass
import json
import os
from pathlib import Path
import sys
from eagle import backup,state
import credentials as db


def main():
    os.umask(0o077)
    os.chdir(db.ROOT)
    parser=argparse.ArgumentParser(description='Eagle AI NVR')
    commands=parser.add_subparsers(dest='command',required=True)
    for k in ('run','init','container'):commands.add_parser(k)
    cmd=commands.add_parser('volume')
    cmd.add_argument('name');cmd.add_argument('path',type=Path)
    store=commands.add_parser('data-store',help='Use a registered local Linux disk for diagnostic logs and recognition DB')
    store.add_argument('volume',nargs='?',help='Volume ID (omit to show current state storage)')
    for k in ('export','verify','restore'):
        cmd=commands.add_parser(k);cmd.add_argument('path',type=Path)
        if k=='restore':cmd.add_argument('--replace',action='store_true')
    args=parser.parse_args()
    if args.command in ('run','container'):
        from eagle import runtime
        state.load_env()
        return getattr(runtime,args.command)()
    if args.command=='volume':
        print('Volume registered:',state.register(args.name,args.path))
        return
    if args.command=='data-store':
        from eagle import data_store
        print(json.dumps(data_store.configure(args.volume) if args.volume else data_store.status(),indent=2))
        return
    if args.command=='init':
        from deploy import ensure_tls
        import web
        if not (db.ROOT/'cameras.json').exists():db.save('cameras.json',{'cameras':{}})
        if not (db.ROOT/'mediamtx.yml').exists():
            state.atomic(db.ROOT/'mediamtx.yml',b'rtspAddress: :8554\nauthInternalUsers:\n  - user: any\n    ips: [127.0.0.1/32]\n    permissions:\n      - action: read\npaths:\n')
            db.save('eagle.json',dict(state.DEFAULT,rtsp=False))
        ensure_tls(db.ROOT)
        web.init_panel()
        if (db.ROOT/'.setup-code').exists():print('Set up admin over HTTPS. Remote setup needs the one-time code in .setup-code.')
        if (db.ROOT/'.web-password').exists():print('Read .web-password once and change the admin password in Users & Permissions.')
        return
    if args.command=='export':
        phrase=getpass.getpass('Recovery passphrase (12+ characters): ')
        if phrase!=getpass.getpass('Repeat recovery passphrase: '):raise state.Error('Passphrases differ.')
        blob=backup.pack(phrase)
        with args.path.open('xb') as f:f.write(blob)
        print('Backup written',args.path)
        return
    if args.path.stat().st_size>backup.LIMIT:raise state.Error('Backup too large.')
    phrase=getpass.getpass('Recovery passphrase: ')
    files,summary=backup.unpack(args.path.read_bytes(),phrase)
    print(json.dumps(summary,indent=2))
    if args.command=='verify':return
    if any((db.ROOT/name).exists() for name in backup.FILES):
        if not args.replace:raise state.Error('Existing settings detected. Stop VMS and pass --replace to overwrite.')
        if (db.ROOT/'panel-auth.json').exists():
            previous=db.ROOT/('before-restore-'+os.urandom(5).hex()+'.eagle')
            state.atomic(previous,backup.pack(phrase))
            print('Previous settings saved with the same passphrase:',previous)
    backup.restore(files)
    print('Settings restored. Check the volume status after startup.')


if __name__=='__main__':
    try:main()
    except (state.Error,OSError) as e:sys.exit(str(e))
