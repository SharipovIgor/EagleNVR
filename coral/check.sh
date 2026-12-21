#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$here"
p=$here/.ai-venv/bin/python3
[ -x "$p" ] || { echo 'Install Eagle AI dependencies first.' >&2; exit 2; }
exec "$p" -m eagle.coral "$@"
