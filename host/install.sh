#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run using sudo on the Linux host.';exit 1; }
base=$(cd -- "$(dirname -- "$0")/.." && pwd)
webuser=${1:?Specify the unprivileged Eagle service user}
uid=$(id -u "$webuser")
gid=$(id -g "$webuser")
[[ $uid -ge 1000 && $uid -lt 60000 ]]
systemctl is-active --quiet eagle-login.service
test -S /run/eagle-saslauthd/mux
test -f /etc/eagle-nvr/pam-users.json
install -d -m 755 -o root -g root /opt/eagle-host-api
install -m 644 -o root -g root "$base/host/worker.py" /opt/eagle-host-api/worker.py
install -m 644 -o root -g root "$base/eagle/linux_auth.py" /opt/eagle-host-api/linux_auth.py
# Existing Linux users still require explicit membership in the root-owned Eagle role map.
# PAM permits regular user accounts, never system accounts.
test -e /etc/eagle-nvr/pam-service.before-host-api || install -m 644 -o root -g root /etc/pam.d/eagle-nvr /etc/eagle-nvr/pam-service.before-host-api
cat >/etc/pam.d/eagle-nvr <<'EOF'
auth requisite pam_succeed_if.so uid >= 1000 uid < 60000
@include common-auth
@include common-account
EOF
cat >/etc/systemd/system/eagle-host-api.service <<EOF
[Unit]
Description=Eagle NVR restricted Linux administration
After=eagle-login.service NetworkManager.service
Requires=eagle-login.service
[Service]
User=root
Group=$gid
RuntimeDirectory=eagle-host-api
RuntimeDirectoryMode=0750
ExecStart=/usr/bin/python3 -E -s /opt/eagle-host-api/worker.py $uid
Restart=on-failure
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now eagle-host-api.service
systemctl restart eagle-host-api.service
systemctl is-active eagle-host-api.service
for i in $(seq 1 25);do test -S /run/eagle-host-api/control && exit 0;sleep .2;done
echo "Host API socket unavailable";exit 1
