#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run this helper as root on the intended Proxmox host.' >&2; exit 1; }
for cmd in pct pvesh pvesm pveam curl sha256sum; do
    command -v "$cmd" >/dev/null || { echo "Missing prerequisite: $cmd" >&2; exit 1; }
done
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
base='https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.1'
for name in eagle-ai-nvr-1.0.1-lxc.tar.gz eagle-ai-nvr-1.0.1-lxc.tar.gz.sha256 proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
86337950181d15dc4dd59326ee6b685a4e3df6565cde49a6c5d4fbaceb49b40a  eagle-ai-nvr-1.0.1-lxc.tar.gz
9f38a280014d974cdff44f101099581c2dda858bccd03aa0083e04596ae2b490  eagle-ai-nvr-1.0.1-lxc.tar.gz.sha256
5a8685e43b5a292be274d824a21bbbf0a4ee86c96cd0d28f958523ee6b43de0c  proxmox-install.sh
c1949c72d1146c5e5be88be590367761bcf4260573cfa19ea66485f5e3ba41fb  proxmox-coral-device.sh
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
./proxmox-install.sh
