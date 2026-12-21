#!/bin/sh
set -eu
cd "$(dirname "$0")"
[ "$(uname -m)" = x86_64 ] || { echo "This pinned binary is for amd64 only" >&2; exit 1; }
mkdir -p bin
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
curl -fL --retry 2 -o "$tmp" https://github.com/bluenviron/mediamtx/releases/download/v1.22.1/mediamtx_v1.22.1_linux_amd64.tar.gz
printf '%s  %s\n' 654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13 "$tmp" | sha256sum -c -
tar -xzf "$tmp" -C bin
bin/mediamtx --version

