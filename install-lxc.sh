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
apt-get install -y python3 python3-venv python3-cryptography python3-yaml ffmpeg openssl iproute2 iputils-ping arp-scan openssh-server openssh-client sudo sasl2-bin ca-certificates libusb-1.0-0 curl unzip tesseract-ocr tesseract-ocr-eng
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
