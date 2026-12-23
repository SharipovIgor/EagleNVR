#!/bin/bash
# Generated release artifact; the checked-in template deliberately cannot install.
set -euo pipefail
version='@RELEASE_VERSION@'
[[ $version =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Build the release artifact first; this is only the bootstrap template.' >&2; exit 1; }
[[ $EUID == 0 ]] || { echo 'Run this helper as root on the intended Proxmox host.' >&2; exit 1; }
for cmd in pct pvesh pvesm pveam curl sha256sum; do
    command -v "$cmd" >/dev/null || { echo "Missing prerequisite: $cmd" >&2; exit 1; }
done
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
base="https://github.com/SharipovIgor/EagleNVR/releases/download/$version"
archive="eagle-ai-nvr-${version#v}-lxc.tar.gz"
for name in "$archive" "$archive.sha256" proxmox-install.sh proxmox-coral-device.sh; do
    curl --proto '=https' --tlsv1.2 -fLsS --retry 2 --max-time 240 "$base/$name" -o "$name"
done
sha256sum -c - <<'CHECKSUMS'
@RELEASE_CHECKSUMS@
CHECKSUMS
chmod +x proxmox-install.sh proxmox-coral-device.sh
# Proxmox extracts the unprivileged rootfs as UID 100000.
# Keep download storage private, but do not inherit umask 077 into pct.
cd /
umask 022
"$work/proxmox-install.sh"
