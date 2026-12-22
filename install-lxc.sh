#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run as root inside the Debian LXC'; exit 1; }
[[ $(uname -m) == x86_64 ]] || { echo 'Requires x86_64'; exit 1; }
source /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 ]] || { echo 'Requires Debian 13'; exit 1; }
base=$(cd "$(dirname "$0")" && pwd)
target=/opt/eagle-nvr
sh "$base/coral/verify-kit.sh"
[[ ! -e $target ]] || { echo 'Existing installation; refusing overwrite'; exit 1; }
apt-get update
apt-get install -y python3 python3-venv python3-cryptography python3-yaml ffmpeg openssl iproute2 iputils-ping arp-scan openssh-server openssh-client sudo sasl2-bin ca-certificates libusb-1.0-0 curl unzip tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim chrony tzdata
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
allow 10.0.0.0/8
allow 172.16.0.0/12
allow 192.168.0.0/16
allow fc00::/7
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
runuser -u eagle-nvr -- python3 "$target/eaglectl.py" init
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
echo 'NTP service started; verify upstream synchronization in System Settings. The Proxmox host must synchronize its shared clock.'
