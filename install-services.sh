#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root=$(pwd -P)
user=$(id -un)
[[ "$root" =~ ^/[a-zA-Z0-9_./-]+$ && "$user" =~ ^[a-zA-Z0-9_-]+$ && "$user" != root ]]
sudo -v
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for name in eagle-nvr.service eagle-web.service eagle-watchdog.service eagle-watchdog.timer; do
  sed -e "s|@ROOT@|$root|g" -e "s|@USER@|$user|g" "systemd/$name" > "$tmp/$name"
done
sudo install -d -m 0755 /usr/local/lib
sudo install -m 0644 systemd/watchdog.py /usr/local/lib/eagle-watchdog.py
sudo install -m 0644 "$tmp"/eagle-* /etc/systemd/system/
for unit in eagle-login eagle-host-api; do
  if systemctl cat "$unit.service" >/dev/null 2>&1; then
    sudo install -d "/etc/systemd/system/$unit.service.d"
    printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nRestart=always\nRestartSec=2\n' | sudo tee "/etc/systemd/system/$unit.service.d/recovery.conf" >/dev/null
  fi
done
sudo systemctl daemon-reload
sudo systemctl enable eagle-nvr.service eagle-web.service eagle-watchdog.timer
# Stop only legacy processes from this project, never unrelated Python processes.
python3 - <<'PY'
import os, pathlib, signal, time
root=pathlib.Path.cwd()
for p in pathlib.Path('/proc').iterdir():
    if not p.name.isdigit(): continue
    try:
        if (p/'cwd').resolve()!=root: continue
        args=(p/'cmdline').read_bytes().split(b'\0')
        if args[1:] in ([b'-u',b'eaglectl.py',b'run',b''],[b'-u',b'web.py',b'']):
            os.kill(int(p.name),signal.SIGTERM)
    except (OSError,PermissionError): pass
time.sleep(5)
PY
sudo systemctl start eagle-nvr.service eagle-web.service eagle-watchdog.timer
systemctl --no-pager status eagle-nvr.service eagle-web.service eagle-watchdog.timer
