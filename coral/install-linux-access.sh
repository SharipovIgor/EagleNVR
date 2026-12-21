#!/bin/sh
# Native Debian only. A container needs explicit host device assignment instead.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run on the native Linux host as root.' >&2; exit 1; }
if systemd-detect-virt --quiet --container 2>/dev/null; then
  echo 'This is a container: assign the specific Coral device from the host.' >&2; exit 2
fi
user=${1:-eagle-nvr}
case "$user" in ''|-*|*[!a-zA-Z0-9_-]*) echo 'Invalid service user.' >&2; exit 2;; esac
id "$user" >/dev/null
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
getent group eagle-coral >/dev/null || groupadd --system eagle-coral
usermod -a -G eagle-coral "$user"
install -m 0644 "$here/99-eagle-coral.rules" /etc/udev/rules.d/99-eagle-coral.rules
udevadm control --reload-rules
echo 'Permissions installed. Reconnect USB, or apply PCIe rules at the next host boot.'
echo 'Restart only the Eagle AI/service at a planned time so it receives the added group.'
