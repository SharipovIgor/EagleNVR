#!/bin/sh
set -eu
cd "$(dirname "$0")"
[ "$(id -u)" != 0 ] || { echo 'Run as the unprivileged NVR account.' >&2; exit 1; }
[ "$(uname -sm)" = 'Linux x86_64' ] || { echo 'This build is for Linux x86_64.' >&2; exit 1; }
for cmd in openssl python3 ffmpeg ffprobe flock;do command -v "$cmd" >/dev/null || { echo "$cmd missing"; exit 1; };done
python3 -c 'import cryptography,yaml,sys;assert sys.version_info>=(3,10)'
exec ./launch.sh
