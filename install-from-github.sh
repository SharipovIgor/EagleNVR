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
base='https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.0'
for name in eagle-ai-nvr-1.0.0-lxc.tar.gz eagle-ai-nvr-1.0.0-lxc.tar.gz.sha256 proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
3cfa35bc86dc29281aab164d67f5d83d273daa96cfa41ff8b18ce195af394acb  eagle-ai-nvr-1.0.0-lxc.tar.gz
c146563962592d9aad74a3ac83a37b6c836d3b0980dd5966280efc4bc2976ecb  eagle-ai-nvr-1.0.0-lxc.tar.gz.sha256
c4d65a17b82b694690d04d2a08f0c5e3ed6fa34c408ecf9377d4bfa25e2de42a  proxmox-install.sh
c1949c72d1146c5e5be88be590367761bcf4260573cfa19ea66485f5e3ba41fb  proxmox-coral-device.sh
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
./proxmox-install.sh
