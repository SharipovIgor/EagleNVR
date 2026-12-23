#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root inside the Debian LXC'; exit 1; }
[[ $(uname -m) == x86_64 ]] || { echo 'Requires x86_64'; exit 1; }
source /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 ]] || { echo 'Requires Debian 13'; exit 1; }
base=$(cd "$(dirname "$0")" && pwd)
target=/opt/eagle-nvr
[[ ! -e $target && ! -e /etc/default/eagle-nvr ]] || { echo 'Existing installation; refusing overwrite'; exit 1; }
# Minimal Debian templates may omit Python or iproute2; bootstrap only
# trusted distribution tooling before validating the packaged source.
if ! command -v python3 >/dev/null || ! command -v ip >/dev/null;then
    apt-get update
    apt-get install -y python3 iproute2
fi
python3 -I -B "$base/release_tools.py" verify "$base"
sh "$base/coral/verify-kit.sh"
# Compute actual container IPv4 policy, not the old test-lab CIDRs.
management_if=${EAGLE_MANAGEMENT_IFACE:-eth0}
camera_if=${EAGLE_CAMERA_IFACE:-eth1}
if [[ ! -e /sys/class/net/$camera_if ]];then
    [[ -z ${EAGLE_CAMERA_IFACE:-} ]] || { echo 'Specified camera interface does not exist'; exit 1; }
    camera_if=$management_if
fi
get_network(){
    local cidr
    for _ in $(seq 1 20);do
        if cidr=$(python3 -I -B "$base/release_tools.py" network "$1" 2>/dev/null);then
            printf '%s\n' "$cidr";return 0
        fi
        sleep 1
    done
    echo "No unique usable IPv4 on $1. Configure the intended interface before installation." >&2
    return 1
}
management_net=$(get_network "$management_if")
camera_net=$(get_network "$camera_if")
echo "Management $management_if: $management_net; camera $camera_if: $camera_net"

# Preserve Proxmox-generated management interfaces; NetworkManager must not
# adopt ifupdown interfaces merely because the package was installed.
install -d -m 0755 /etc/NetworkManager/conf.d
cat >/etc/NetworkManager/conf.d/90-eagle-ifupdown.conf <<'NM'
[ifupdown]
managed=false
NM
apt-get update
apt-get install -y python3 python3-venv python3-cryptography python3-yaml ffmpeg openssl iproute2 iputils-ping arp-scan openssh-server openssh-client sudo sasl2-bin ca-certificates libusb-1.0-0 curl unzip tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim chrony tzdata dnsmasq-base network-manager ifupdown
# The LXC shares the Proxmox host clock. Serve NTP without CAP_SYS_TIME.
# No local-clock fallback: clients are served only after upstream synchronization.
# Keep the Proxmox host synchronized as well: -x cannot discipline the shared clock.
systemctl disable --now chrony.service 2>/dev/null || true
install -d -m 0755 -o root -g root /etc/eagle-nvr
cat >/etc/eagle-nvr/chrony.conf <<'NTP'
pool pool.ntp.org iburst
driftfile /var/lib/chrony/eagle.drift
allow 127.0.0.1/32
allow ::1/128
# Deliberately deny other client subnets until the authorized administrator
# selects a camera LAN and applies restricted NTP access in Eagle.
# chronyc monitoring only on local loopback; no remote command exposure.
bindcmdaddress 127.0.0.1
bindcmdaddress ::1
cmdport 323
NTP
chmod 0644 /etc/eagle-nvr/chrony.conf
cat >/etc/systemd/system/eagle-ntp.service <<'NTP_UNIT'
[Unit]
Description=Eagle NVR camera NTP server
Wants=network-online.target
After=network-online.target
Conflicts=chrony.service ntpsec.service
[Service]
Type=simple
RuntimeDirectory=chrony
RuntimeDirectoryMode=0755
ExecStart=/usr/sbin/chronyd -n -x -f /etc/eagle-nvr/chrony.conf
Restart=on-failure
RestartSec=5s
[Install]
WantedBy=multi-user.target
NTP_UNIT
systemctl daemon-reload
systemctl enable --now eagle-ntp.service
systemctl is-active --quiet eagle-ntp.service
getent passwd eagle-nvr >/dev/null || useradd -m -s /usr/sbin/nologin eagle-nvr
install -d -m 750 -o eagle-nvr -g eagle-nvr "$target"
cp -a "$base"/. "$target"/
chown -R eagle-nvr:eagle-nvr "$target"
if [[ ${EAGLE_CORAL_TEST_RUNTIME:-0} == 1 ]]; then
    "$target/coral/install-test-runtime.sh" --accept-upstream-test-license
fi
runuser -u eagle-nvr -- python3 -m venv "$target/.ai-venv"
runuser -u eagle-nvr -- "$target/.ai-venv/bin/pip" install --no-cache-dir -r "$target/requirements-ai.txt"
(cd "$target"; runuser -u eagle-nvr -- .ai-venv/bin/python -m eagle.recognition provision)
install -o root -g root -m 0644 /dev/stdin /etc/default/eagle-nvr <<EOF
WEB_ALLOWED_NET=$management_net
CAMERA_NET=$camera_net
EOF
runuser -u eagle-nvr -- env WEB_ALLOWED_NET="$management_net" CAMERA_NET="$camera_net" python3 "$target/eaglectl.py" init
install -d -m 0755 /usr/local/lib
install -o root -g root -m 0644 "$base/systemd/watchdog.py" /usr/local/lib/eagle-watchdog.py
units=$(mktemp -d)
trap 'rm -rf "$units"' EXIT
for unit in eagle-nvr.service eagle-web.service eagle-watchdog.service eagle-watchdog.timer; do
    sed -e "s|@ROOT@|$target|g" -e 's|@USER@|eagle-nvr|g' "$base/systemd/$unit" > "$units/$unit"
    install -o root -g root -m 0644 "$units/$unit" "/etc/systemd/system/$unit"
done
"$base/updates/install-service.sh" "$(id -u eagle-nvr)"
if [[ -n ${EAGLE_LINUX_ADMIN:-} ]]; then
    "$base/host/install-login.sh" eagle-nvr "$EAGLE_LINUX_ADMIN"
    "$base/host/install.sh" eagle-nvr
    install -o root -g root -m 0755 "$base/system-netctl.py" /usr/local/sbin/camera-gateway-netctl
    # Only the validated JSON protocol on stdin; no arbitrary command arguments.
    printf '%s\n' 'eagle-nvr ALL=(root) NOPASSWD: /usr/local/sbin/camera-gateway-netctl ""' > "$units/eagle-network"
    chmod 0440 "$units/eagle-network"
    visudo -cf "$units/eagle-network"
    install -o root -g root -m 0440 "$units/eagle-network" /etc/sudoers.d/eagle-network
    cat >/etc/systemd/system/camera-gateway-net-recover.service <<'NET_RECOVER'
[Unit]
Description=Recover unconfirmed Eagle network settings after reboot
ConditionPathExists=/var/lib/camera-gateway-netctl/pending.json
After=network-online.target
Before=eagle-nvr.service eagle-web.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/camera-gateway-netctl --rollback
[Install]
WantedBy=multi-user.target
NET_RECOVER
    systemctl daemon-reload
    systemctl enable camera-gateway-net-recover.service
    systemctl is-active --quiet eagle-host-api.service
else
    echo 'Host network administration and Linux PAM login not enabled. Rerun the documented helper setup for an existing regular administrator.'
fi
# This script only runs in the new, dedicated Eagle container.
install -d -m 0755 /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/60-eagle-bounded.conf <<'JOURNAL'
[Journal]
SystemMaxUse=64M
RuntimeMaxUse=32M
SystemKeepFree=256M
JOURNAL
systemctl restart systemd-journald || true
apt-get clean
systemctl daemon-reload
systemctl enable --now eagle-nvr.service eagle-web.service eagle-watchdog.timer
for unit in eagle-nvr.service eagle-web.service eagle-watchdog.timer; do
    systemctl is-active --quiet "$unit"
done
echo 'Initial setup code:'
cat "$target/.setup-code"
echo
echo 'Open https://CONTAINER-IP:8443/'
echo 'NTP service started on loopback; use an authorized administrator to configure the camera subnet. The Proxmox host must synchronize its shared clock.'
