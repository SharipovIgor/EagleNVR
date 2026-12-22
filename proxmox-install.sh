#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root on Proxmox VE'; exit 1; }
for cmd in pct pvesm pveam pvesh; do command -v "$cmd" >/dev/null; done
base=$(cd "$(dirname "$0")" && pwd)
archive="$base/eagle-ai-nvr-1.0.3-lxc.tar.gz"
checksum="$archive.sha256"
[[ -f $archive && -f $checksum ]] || { echo "Place the matching archive and SHA-256 file beside this script."; exit 1; }
[[ "$(<"$checksum")" =~ ^([0-9a-f]{64})[[:space:]]+eagle-ai-nvr-1\.0\.3-lxc\.tar\.gz$ ]] || { echo 'Invalid checksum file'; exit 1; }
expected=${BASH_REMATCH[1]}
actual=$(sha256sum "$archive")
[[ "${actual%% *}" == "$expected" ]] || { echo 'Archive checksum mismatch'; exit 1; }
read -rp "Container ID [$(pvesh get /cluster/nextid)]: " ctid
ctid=${ctid:-$(pvesh get /cluster/nextid)}
[[ $ctid =~ ^[0-9]+$ ]] || exit 1
if pct status "$ctid" >/dev/null 2>&1; then echo 'Container already exists'; exit 1; fi
pvesm status
read -rp 'Root disk storage [local-lvm]: ' storage
storage=${storage:-local-lvm}
read -rp 'Template storage [local]: ' templates
templates=${templates:-local}
read -rp 'Management bridge [vmbr0]: ' bridge
bridge=${bridge:-vmbr0}
read -rp 'Camera bridge (optional, blank to skip): ' camera
read -rp 'Camera IPv4/CIDR (blank to use DHCP): ' cameraip
cameraip=${cameraip:-dhcp}
read -rp 'CPU cores [2]: ' cores
cores=${cores:-2}
read -rp 'Memory MiB [4096]: ' memory
memory=${memory:-4096}
read -rp 'Root disk GiB [8]: ' rootsize
rootsize=${rootsize:-8}
[[ $cores =~ ^[1-9][0-9]*$ && $memory =~ ^[1-9][0-9]*$ && $rootsize =~ ^[1-9][0-9]*$ ]] || { echo 'Enter positive integer container resources.'; exit 1; }
(( cores>=1 && memory>=2048 && rootsize>=8 )) || { echo 'Use at least 2 GiB RAM and 8 GiB root disk.'; exit 1; }
pveam update
template=$(pveam available --section system | awk '$2 ~ /^debian-13-standard_.*_amd64.tar/ {print $2}' | sort -V | tail -1)
[[ -n $template ]] || { echo 'Debian 13 template unavailable'; exit 1; }
if ! pveam list "$templates" | grep -Fq "$template"; then pveam download "$templates" "$template"; fi
args=(--hostname eagle-nvr --unprivileged 1 --cores "$cores" --memory "$memory" --swap 512 --rootfs "$storage:$rootsize" --net0 "name=eth0,bridge=$bridge,ip=dhcp" --onboot 1)
if [[ -n $camera ]]; then args+=(--net1 "name=eth1,bridge=$camera,ip=$cameraip"); fi
coral_node=''
test_runtime=0
if [[ -x $base/proxmox-coral-device.sh ]]; then
    echo 'Accessible Coral nodes (blank list is allowed):'
    "$base/proxmox-coral-device.sh" --list
    read -rp 'Coral node to attach (optional): ' coral_node
    if [[ -n $coral_node ]];then
        "$base/proxmox-coral-device.sh" --check "$coral_node" || { echo 'Coral node is not ready; no container was changed.';exit 1; }
        echo 'Google release-grouper runtime is for testing only unless separately licensed:'
        echo 'https://github.com/google-coral/libedgetpu/releases/tag/release-grouper'
        read -rp 'Accept upstream testing terms and fetch the standard runtime in this container? [y/N]: ' accept
        [[ $accept != y && $accept != Y ]] || test_runtime=1
    fi
fi
echo "Creating CT $ctid with $cores cores, $memory MiB RAM and $rootsize GiB root disk." 
read -rp 'Continue? [y/N]: ' confirm
[[ $confirm == y || $confirm == Y ]] || exit 0
pct create "$ctid" "$templates:vztmpl/$template" "${args[@]}"
pct start "$ctid"
pct push "$ctid" "$archive" /root/eagle-release.tar.gz
pct exec "$ctid" -- tar -xzf /root/eagle-release.tar.gz -C /root
pct exec "$ctid" -- env EAGLE_CORAL_TEST_RUNTIME="$test_runtime" bash /root/eagle-ai-nvr-1.0.3-lxc/install-lxc.sh
pct exec "$ctid" -- rm -f /root/eagle-release.tar.gz
if [[ -n $coral_node ]];then
    uid=$(pct exec "$ctid" -- id -u eagle-nvr)
    gid=$(pct exec "$ctid" -- id -g eagle-nvr)
    pct shutdown "$ctid" --timeout 60
    if ! "$base/proxmox-coral-device.sh" "$ctid" "$coral_node" "$uid" "$gid";then
        pct start "$ctid"
        echo 'Coral mapping failed; the container was restarted unmodified and can use CPU.' >&2
        exit 1
    fi
    pct start "$ctid"
    if ! pct exec "$ctid" -- runuser -u eagle-nvr -- /opt/eagle-nvr/coral/check.sh;then
        echo 'Coral inference is not verified. Eagle can run on CPU; check the runtime and device permissions.' >&2
    fi
fi
for unit in eagle-nvr.service eagle-web.service eagle-watchdog.timer; do
    pct exec "$ctid" -- systemctl is-active "$unit"
done
pct exec "$ctid" -- hostname -I
echo "Installation finished. Open HTTPS on port 8443."
