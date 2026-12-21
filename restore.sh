#!/bin/sh
set -eu
[ "$#" -ge 1 ] || { echo 'Usage: ./restore.sh /path/to/file.eagle [--replace]' >&2; exit 2; }
file=$(realpath "$1")
shift
cd "$(dirname "$0")"
python3 eaglectl.py restore "$file" "$@"
exec ./launch.sh
