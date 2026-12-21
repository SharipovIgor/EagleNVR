#!/bin/bash
set -euo pipefail
# This helper never mounts the entire USB bus or changes kernel/boot settings.
usb_nodes(){
    local a vendor product bus dev typed
    for a in /sys/bus/usb/devices/*;do
        [[ -r $a/idVendor && -r $a/idProduct && -r $a/busnum && -r $a/devnum ]] || continue
        read -r vendor < "$a/idVendor"; read -r product < "$a/idProduct"
        [[ $vendor:$product == 18d1:9302 ]] || continue
        read -r bus < "$a/busnum"; read -r dev < "$a/devnum"
        [[ $bus =~ ^[0-9]{1,3}$ && $dev =~ ^[0-9]{1,3}$ ]] || continue
        printf -v typed '/dev/bus/usb/%03d/%03d' "$((10#$bus))" "$((10#$dev))"
        [[ ! -L $typed && -c $typed ]] && printf '%s\n' "$typed"
    done
    return 0
}
pci_nodes(){
    local n
    for n in /dev/apex_*;do
        [[ $n =~ ^/dev/apex_[0-9]+$ && ! -L $n && -c $n ]] && printf '%s\n' "$n"
    done
    return 0
}
nodes(){ pci_nodes; usb_nodes; }
case "${1:-}" in
 --list) nodes;exit 0;;
 --check) [[ $# == 2 ]] && nodes | grep -Fxq -- "$2";exit $?;;
esac
[[ $EUID == 0 ]] || { echo 'Run as root on the Proxmox host.' >&2;exit 1; }
[[ $# == 4 && $1 =~ ^[1-9][0-9]{1,8}$ && $3 =~ ^[1-9][0-9]{0,8}$ && $4 =~ ^[1-9][0-9]{0,8}$ ]] || {
    echo 'Usage: proxmox-coral-device.sh CTID /dev/apex_N-or-USB-node service_UID service_GID' >&2;exit 2
}
ct=$1;dev=$2;uid=$3;gid=$4
nodes | grep -Fxq -- "$dev" || { echo 'Select a real /dev/apex_N or an initialized 18d1:9302 Coral USB device.' >&2;exit 2; }
command -v pct >/dev/null
[[ $(pct status "$ct") == 'status: stopped' ]] || { echo 'Stop the test container first. This helper does not stop it.' >&2;exit 2; }
config=$(pct config "$ct")
[[ $(grep '^unprivileged: ' <<<"$config") == 'unprivileged: 1' ]] || { echo 'Expected an unprivileged Eagle LXC.' >&2;exit 2; }
if grep -Fq -- "$dev" <<<"$config";then echo 'Device already assigned. No change.';exit 0;fi
for slot in $(seq 0 15);do
    if ! grep -Eq "^dev$slot:" <<<"$config";then
        pct set "$ct" "--dev$slot" "path=$dev,uid=$uid,gid=$gid,mode=0660"
        echo "Assigned dev$slot to the Eagle service UID/GID. Start the container and run coral/check.sh."
        exit 0
    fi
done
echo 'No free device slot.' >&2
exit 2
