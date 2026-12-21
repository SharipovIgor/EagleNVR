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
base='https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.0-dev.5'
for name in eagle-ai-nvr-1.0.0-dev.5-lxc.tar.gz eagle-ai-nvr-1.0.0-dev.5-lxc.tar.gz.sha256 proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
2ae182d025724362f0090c2331fbc80edb78ae9acfc931005662fe9d2bddced8  eagle-ai-nvr-1.0.0-dev.5-lxc.tar.gz
a7c8d5ade5b8ccb77bfc85ddc3dfe364df6576ad50802d6fb56bbe87ec5d345c  eagle-ai-nvr-1.0.0-dev.5-lxc.tar.gz.sha256
1395ce4d677f68702e2cf127d82786affc9d50ea7a075dfd5548002a89647a06  proxmox-install.sh
c1949c72d1146c5e5be88be590367761bcf4260573cfa19ea66485f5e3ba41fb  proxmox-coral-device.sh
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
./proxmox-install.sh
