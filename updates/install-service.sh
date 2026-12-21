#!/bin/sh
# Run once on the APT host. No web-writable files are imported by the privileged service.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo 'Run this installer with sudo on the VMS host.' >&2; exit 1; }
uid=${1:-}
case "$uid" in ''|*[!0-9]*) echo 'Expected the numeric, non-root uid of the VMS web process.' >&2; exit 1;; esac
[ "$uid" -gt 0 ] || exit 1
[ -d /run/systemd/system ] && [ -x /usr/bin/apt-get ] || { echo 'The package service requires a Debian-family APT host running systemd.' >&2; exit 1; }
install -d -o root -g root -m 0755 /usr/local/libexec/camera-gateway-updates
install -o root -g root -m 0644 worker.py /usr/local/libexec/camera-gateway-updates/worker.py
temp=$(mktemp -d)
trap 'rm -f "$temp/camera-gateway-updates.socket" "$temp/camera-gateway-updates.service"; rmdir "$temp"' EXIT
for t in socket service; do
  name=camera-gateway-updates.$t
  sed "s/@UID@/$uid/g" "$name.in" > "$temp/$name"
  install -o root -g root -m 0644 "$temp/$name" "/etc/systemd/system/$name"
done
systemctl daemon-reload
systemctl stop camera-gateway-updates.socket camera-gateway-updates.service
systemctl enable --now camera-gateway-updates.socket
systemctl is-active --quiet camera-gateway-updates.socket
/usr/bin/python3 -I -B - "$uid" <<'PY'
import os,socket,sys,json
os.setgroups([])
os.setgid(65534)
os.setuid(int(sys.argv[1]))
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
    s.settimeout(6)
    s.connect('/run/camera-gateway-updates.sock')
    s.sendall(b'status\n')
    result=json.loads(s.makefile('rb').readline(2000000))
    if 'phase' not in result:sys.exit('Update service health check failed')
    print('APT service ready · '+result['host'])
PY
