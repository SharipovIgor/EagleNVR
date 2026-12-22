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
base='https://github.com/SharipovIgor/EagleNVR/releases/download/v1.0.3'
for name in eagle-ai-nvr-1.0.3-lxc.tar.gz eagle-ai-nvr-1.0.3-lxc.tar.gz.sha256 proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
2ca032d5e94cdf6f77dc043b814ef25fd1d15fda0fbd224564711de36eb2d65f  eagle-ai-nvr-1.0.3-lxc.tar.gz
cecf18c57897919f629dc9b72f314eee05419c8fd1bd00bd46dd1dbaef2a35d6  eagle-ai-nvr-1.0.3-lxc.tar.gz.sha256
676ade9190d75dd0465c82208489f77a1ea77db04c850a4534f39c210c0a7841  proxmox-install.sh
c1949c72d1146c5e5be88be590367761bcf4260573cfa19ea66485f5e3ba41fb  proxmox-coral-device.sh
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
./proxmox-install.sh
