#!/bin/sh
# Upgrade the existing source installation. The argument may be omitted for a unique standard location.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
base=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
mode=full
case "${1:-}" in --files-only) mode=files;shift;; --check) mode=check;shift;; esac
if [ "$#" -gt 1 ]; then echo 'Usage: ./upgrade.sh [--check | --files-only] [project-directory]' >&2; exit 2; fi
if [ "$#" -eq 1 ]; then
    dest=$1
else
    dest=
    for path in /opt/eagle-nvr /opt/camera-gateway /home/*/camera-gateway; do
        if [ -f "$path/web.py" ] && [ -f "$path/cameras.json" ]; then
            [ -z "$dest" ] || { echo 'Multiple installations. Specify the project directory.' >&2; exit 2; }
            dest=$path
        fi
    done
fi
[ -n "$dest" ] && [ -d "$dest" ] || { echo 'Specify the existing camera-gateway directory.' >&2; exit 2; }
dest=$(CDPATH='' cd -- "$dest" && pwd -P)
[ "$dest" != "$base" ] && [ -f "$dest/web.py" ] && [ ! -L "$dest/web.py" ] || { echo 'Select the existing VMS directory, separate from this archive.' >&2; exit 2; }
uid=$(stat -c %u "$dest/web.py")
[ "$uid" -gt 0 ] || { echo 'The VMS web files must belong to an unprivileged service account.' >&2; exit 2; }
cd "$base"
if [ "$mode" = full ]; then
    for unit in eagle-web.service eagle-nvr.service camera-gateway-web.service camera-gateway.service; do
        if systemctl is-active --quiet "$unit" 2>/dev/null;then
            echo "Stop the supervised services and use --files-only, then start your services." >&2
            exit 1
        fi
    done
fi
exec /usr/bin/python3 -I -B deploy.py "$dest" "$uid" "$mode"
