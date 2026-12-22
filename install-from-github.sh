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
base='https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.2'
for name in eagle-ai-nvr-1.0.2-lxc.tar.gz eagle-ai-nvr-1.0.2-lxc.tar.gz.sha256 proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
b2a97916d2c2344b257e11f5ccf050812061e32779549a5b259eec3cadf06801  eagle-ai-nvr-1.0.2-lxc.tar.gz
21dc6c9df8a9a797244a07fe19b0c8ef91bbb84865ad6bf762e7daccae999d32  eagle-ai-nvr-1.0.2-lxc.tar.gz.sha256
c49c93fec795feda069520295960cab8f58da60eb101a2b1fa0b39b92571e365  proxmox-install.sh
c1949c72d1146c5e5be88be590367761bcf4260573cfa19ea66485f5e3ba41fb  proxmox-coral-device.sh
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
./proxmox-install.sh
